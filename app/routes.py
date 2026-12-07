from flask import request, jsonify
import logging
import json
import time
import threading
from video_processing import handle_video_url, get_audio_language_options, set_emit_function
from utils import play_notification_sound, save_license_key, get_license_key, load_settings, save_settings, save_download_path, open_sounds_folder, validate_youtube_url, update_current_project_path
from config import LICENSE_API_URL, API_TIMEOUT, LICENSE_CACHE_DURATION, APP_VERSION
import os
import sys
import requests
import socket
import security
import sites
import platform
import re
import tempfile
import subprocess

# Global variable to track current download for cancellation
current_download = {'process': None, 'ydl': None, 'cancel_callback': None}
current_download_lock = threading.Lock()

# License validation cache to avoid repeated API calls
license_cache = {'key': None, 'is_valid': False, 'timestamp': 0}

# Downloads currently running, so that a double click (or a click, a cancel that
# came too early to stop anything, and another click) does not start a second
# download of the same thing writing to the same files.
_active_downloads = set()
_active_downloads_lock = threading.Lock()


def download_key(video_url, download_type, current_time=None):
    if current_time is not None:
        try:
            return (video_url, 'clip', int(float(current_time)))
        except (TypeError, ValueError):
            return (video_url, 'clip', str(current_time))
    return (video_url, download_type)


def begin_download(key):
    """Register a download; False when the same one is already running."""
    with _active_downloads_lock:
        if key in _active_downloads:
            return False
        _active_downloads.add(key)
        return True


def end_download(key):
    with _active_downloads_lock:
        _active_downloads.discard(key)


def get_current_download():
    """Get the current download structure for cancellation purposes"""
    return current_download

def reset_current_download():
    """Reset the current download structure"""
    with current_download_lock:
        current_download['process'] = None
        current_download['ydl'] = None
        current_download['cancel_callback'] = None


def parse_youtube_time_param(value):
    """Parse a YouTube t=/start= URL value into seconds.

    Accepts '246', '246s', '4m6s', '1h2m3s'. Returns float or None.
    """
    if not value:
        return None
    value = str(value).strip()
    if re.fullmatch(r'\d+(\.\d+)?', value):
        return float(value)
    m = re.fullmatch(r'(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?', value)
    if m and any(m.groups()):
        h, mnt, s = (int(g) if g else 0 for g in m.groups())
        return float(h * 3600 + mnt * 60 + s)
    return None


def resolve_clip_anchor_time(current_time, video_url):
    """Pick the clip anchor: the player's reported time, or the URL timestamp.

    YouTube's watch page can contain several <video> elements, and the
    extension sometimes reads currentTime=0 from the wrong one. A reported
    time of ~0 is almost never what the user meant, so when the URL carries
    a t=/start= parameter we trust that instead. Returns (seconds, source).
    """
    try:
        reported = float(current_time) if current_time is not None else None
    except (TypeError, ValueError):
        reported = None

    if reported is not None and reported > 0.5:
        return reported, 'player'

    try:
        from urllib.parse import urlparse, parse_qs
        qs = parse_qs(urlparse(video_url).query)
        for key in ('t', 'start'):
            if key in qs:
                url_time = parse_youtube_time_param(qs[key][0])
                if url_time is not None and url_time > 0:
                    return url_time, f'url ({key}=)'
    except Exception as e:
        logging.debug(f"Could not parse URL time parameter: {e}")

    return (reported if reported is not None else 0.0), 'player'

def register_routes(app, socketio, settings, emit_fn=None):

    # Use the emit_fn passed from YoutubetoPremiere to avoid a circular import.
    # (Previously this did `from YoutubetoPremiere import emit_to_client_type` which
    # re-executed all of YoutubetoPremiere's module-level code a second time.)
    emit_to_client_type = emit_fn

    # Set the emit function for video_processing to use
    set_emit_function(emit_to_client_type)
    
    # No 'connect' / 'disconnect' handlers here. Flask-SocketIO keeps ONE handler
    # per event, and register_routes() runs after YoutubetoPremiere.py's module-
    # level decorators - so the ones that used to sit here silently replaced the
    # real handlers, the only place connected_clients is filled. The Premiere
    # panel was therefore never registered as a 'premiere' client ("[CONNECTED]
    # New connection attempt" never appeared in any log, only "Client connected
    # to route handler"), and every targeted emit fell back to a broadcast.
    # The real handler already sends connection_status.

    @app.route('/')
    def root():
        return "Premiere is alive", 200
    
    @app.route('/health')
    def health_check():
        return jsonify({'status': 'ok'}), 200

    @app.route('/get-version', methods=['GET'])
    def get_version():
        return jsonify(version=APP_VERSION)

    @app.route('/check-updates', methods=['GET'])
    def check_updates():
        """Check for available updates from GitHub releases"""
        try:
            # Current version from config
            current_version = APP_VERSION
            
            # Detect OS
            system = platform.system().lower()
            machine = platform.machine().lower()
            
            # Determine OS type for download links
            if system == 'darwin':
                os_type = 'mac_arm64'
            elif system == 'windows':
                os_type = 'windows'
            else:
                os_type = 'unknown'
            
            # Check GitHub releases API
            github_api_url = 'https://api.github.com/repos/Selgy/YoutubetoPremiere-V2/releases/latest'
            
            try:
                response = requests.get(github_api_url, timeout=10)
                logging.info(f"GitHub API response status: {response.status_code}")
                
                if response.status_code == 200:
                    release_data = response.json()
                    latest_version = release_data.get('tag_name', '').lstrip('v')
                    release_notes = release_data.get('body', '')
                    release_date = release_data.get('published_at', '')
                    
                    # Compare versions
                    def version_tuple(v):
                        return tuple(map(int, (v.split("."))))
                    
                    is_newer = False
                    try:
                        is_newer = version_tuple(latest_version) > version_tuple(current_version)
                    except Exception:
                        is_newer = latest_version != current_version
                    
                    # Generate download URLs based on OS (using latest links)
                    download_urls = {}
                    base_url = "https://github.com/Selgy/YoutubetoPremiere-V2/releases/latest/download"
                    
                    download_urls['windows'] = f"{base_url}/YouTubetoPremiere-Setup.exe"
                    download_urls['mac_arm64'] = f"{base_url}/YouTubetoPremiere-macOS.pkg"
                    
                    # Get the appropriate download URL for current OS
                    download_url = download_urls.get(os_type)
                    
                    return jsonify({
                        'current_version': current_version,
                        'latest_version': latest_version,
                        'has_update': is_newer,
                        'os_type': os_type,
                        'download_url': download_url,
                        'all_download_urls': download_urls,
                        'release_notes': release_notes,
                        'release_date': release_date,
                        'success': True
                    })
                elif response.status_code == 404:
                    # Repository not found or not public
                    return jsonify({
                        'current_version': current_version,
                        'latest_version': current_version,
                        'has_update': False,
                        'os_type': os_type,
                        'success': True,
                        'message': 'Repository not found. You have the latest available version.'
                    })
                else:
                    return jsonify({
                        'current_version': current_version,
                        'success': False,
                        'error': f'GitHub API returned status {response.status_code}'
                    })
                    
            except requests.RequestException as e:
                logging.error(f"Network error checking updates: {e}")
                return jsonify({
                    'current_version': current_version,
                    'latest_version': current_version,
                    'has_update': False,
                    'os_type': os_type,
                    'success': True,
                    'message': 'Unable to check for updates. You may be offline or GitHub is unavailable.'
                })
                
        except Exception as e:
            logging.error(f"Error checking updates: {e}")
            return jsonify({
                'current_version': current_version,
                'success': False,
                'error': str(e)
            }), 500

    @app.route('/install-update', methods=['POST'])
    def install_update():
        """Download the latest installer and launch it (Windows: silent NSIS, Mac: open PKG)"""
        import tempfile
        import threading

        try:
            data = request.json or {}
            download_url = str(data.get('download_url') or '').strip()
            if not download_url:
                return jsonify({'success': False, 'error': 'No download URL provided'}), 400
            # The file is executed afterwards: only our own release assets.
            if not security.is_trusted_update_url(download_url):
                logging.warning(f"[Update] Refused untrusted download URL: {download_url[:120]}")
                return jsonify({'success': False, 'error': 'Untrusted download URL'}), 400

            system = platform.system().lower()
            filename = 'YouTubetoPremiere-Setup.exe' if system == 'windows' else 'YouTubetoPremiere-macOS.pkg'

            def _download_and_install():
                try:
                    tmp_dir = tempfile.mkdtemp(prefix='ytpp_update_')
                    installer_path = os.path.join(tmp_dir, filename)

                    logging.info(f"[Update] Downloading installer from {download_url}")
                    socketio.emit('update_progress', {'status': 'downloading', 'progress': 0})

                    r = requests.get(download_url, stream=True, timeout=300)
                    r.raise_for_status()
                    total = int(r.headers.get('content-length', 0))
                    downloaded = 0

                    with open(installer_path, 'wb') as f:
                        for chunk in r.iter_content(chunk_size=65536):
                            if chunk:
                                f.write(chunk)
                                downloaded += len(chunk)
                                if total:
                                    pct = int(downloaded / total * 100)
                                    socketio.emit('update_progress', {
                                        'status': 'downloading',
                                        'progress': pct,
                                        'downloaded_mb': round(downloaded / 1048576, 1),
                                        'total_mb': round(total / 1048576, 1)
                                    })

                    logging.info(f"[Update] Download complete: {installer_path}")
                    socketio.emit('update_progress', {'status': 'launching', 'progress': 100})

                    if system == 'windows':
                        # NSIS silent install — runs in background, replaces files, restarts are handled by installer
                        subprocess.Popen([installer_path, '/S'], close_fds=True)
                    elif system == 'darwin':
                        # `open` hands the PKG to Installer.app — macOS shows its standard install UI
                        os.chmod(installer_path, 0o755)
                        subprocess.Popen(['open', installer_path], close_fds=True)
                    else:
                        socketio.emit('update_progress', {'status': 'error', 'error': f'Unsupported OS: {system}'})
                        return

                    socketio.emit('update_progress', {'status': 'done'})

                except Exception as e:
                    logging.error(f"[Update] Install failed: {e}")
                    socketio.emit('update_progress', {'status': 'error', 'error': str(e)})

            t = threading.Thread(target=_download_and_install, daemon=True)
            t.start()
            return jsonify({'success': True, 'message': 'Download started'})

        except Exception as e:
            logging.error(f"[Update] Unexpected error: {e}")
            return jsonify({'success': False, 'error': str(e)}), 500

    @app.route('/settings', methods=['GET', 'POST'])
    def handle_settings():
        if request.method == 'GET':
            try:
                return jsonify(security.public_settings(load_settings())), 200
            except Exception as e:
                logging.error(f"Error reading settings: {e}")
                return jsonify(error=str(e)), 500
        else:  # POST
            try:
                # Whitelisted keys only, merged into what is on disk: the licence
                # key is never accepted here and never overwritten from a stale copy.
                new_settings = security.filter_writable_settings(request.get_json(silent=True))
                current = load_settings()
                current.update(new_settings)
                settings.update(new_settings)
                if save_settings(current):
                    return jsonify(success=True), 200
                else:
                    return jsonify(success=False, error="Failed to save settings"), 500
            except Exception as e:
                logging.error(f"Error saving settings: {e}")
                return jsonify(success=False, error=str(e)), 500

    @app.route('/send-url', methods=['POST'])
    def send_url_route():
        """Legacy endpoint for Chrome extension compatibility"""
        try:
            data = request.json
            if data is None:
                logging.error("No JSON data received in send-url request")
                return jsonify({'error': 'No JSON data received'}), 400
                
            # Support both old and new formats
            video_url = data.get('url') or data.get('videoUrl')
            cookies = data.get('cookies', [])
            user_agent = data.get('userAgent', '')
            download_type = data.get('type') or data.get('downloadType', 'full')
            
            logging.info(f"Legacy send-url endpoint called with URL: {video_url}")
            logging.info(f"Received cookies: {len(cookies)} cookies")
            logging.info(f"Download type: {download_type}")
            
            if not video_url:
                return jsonify({'error': 'No URL provided'}), 400
                
            # YouTube, TikTok, Instagram, X or Dailymotion (see sites.py)
            if not sites.is_supported_url(video_url):
                return jsonify({'error': 'Unsupported site'}), 400
            
            # Load current settings
            current_settings = load_settings()
            
            active_key = download_key(video_url, download_type, data.get('currentTime'))
            if not begin_download(active_key):
                logging.info(f"Same download already in progress, ignoring duplicate request: {video_url}")
                return jsonify({'success': True, 'duplicate': True, 'message': 'Download already in progress'}), 202

            # Reset current download structure before starting new download
            reset_current_download()
            logging.info(f"Reset current_download structure before starting {download_type} download (legacy route)")
            
            # Emit start event to all connected clients
            socketio.emit('download_started', {'url': video_url})
            
            # IMPORTANT: Return response immediately to avoid "write() before start_response" error
            # Process download asynchronously in background thread
            def process_legacy_download_async():
                try:
                    # Check for clip parameters from old format
                    current_time = data.get('currentTime')
                    
                    if current_time is not None:
                        # Handle clip request with old format
                        download_type_async = 'clip'
                        current_time, time_source = resolve_clip_anchor_time(current_time, video_url)
                        logging.info(f"Clip anchor time: {current_time}s (source: {time_source})")
                        seconds_before = float(current_settings.get('secondsBefore', 15))
                        seconds_after = float(current_settings.get('secondsAfter', 15))

                        clip_start = max(0, current_time - seconds_before)
                        clip_end = current_time + seconds_after
                        
                        result = handle_video_url(
                            video_url=video_url, 
                            download_type='clip',
                            current_download=current_download, 
                            socketio=socketio,
                            clip_start=clip_start,
                            clip_end=clip_end,
                            settings=current_settings,
                            cookies=cookies,
                            user_agent=user_agent
                        )
                    else:
                        # Use the same logic as handle_video_url_route for consistency
                        result = handle_video_url(
                            video_url=video_url, 
                            download_type=download_type,
                            current_download=current_download, 
                            socketio=socketio,
                            settings=current_settings,
                            cookies=cookies,  # Now using actual cookies from Chrome extension
                            user_agent=user_agent
                        )
                    
                    # Log result and notify client of errors
                    if 'error' in result:
                        logging.error(f"Legacy download failed: {result['error']}")
                        # CRITICAL: Notify client of error so it doesn't stay stuck at 0%
                        socketio.emit('download-failed', {'message': result['error']})
                        socketio.emit('percentage', {'percentage': 'Erreur'})
                    else:
                        logging.info(f"Legacy download completed successfully: {result.get('path', 'unknown')}")
                        
                except Exception as async_error:
                    error_message = f"Error in async legacy download processing: {str(async_error)}"
                    logging.error(error_message, exc_info=True)
                    # CRITICAL: Notify client of error so it doesn't stay stuck
                    try:
                        socketio.emit('download-failed', {'message': error_message})
                        socketio.emit('percentage', {'percentage': 'Erreur'})
                    except Exception:
                        logging.error("Could not emit error to client")
                finally:
                    end_download(active_key)
            
            # Start download in background thread
            try:
                download_thread = threading.Thread(target=process_legacy_download_async, daemon=True)
                download_thread.start()
            except RuntimeError as thread_err:
                end_download(active_key)
                error_message = f"Could not start download thread: {str(thread_err)}"
                logging.error(error_message)
                socketio.emit('download-failed', {'message': error_message})
                return jsonify({'error': error_message}), 500

            # Return immediately with 202 Accepted status
            return jsonify({'success': True, 'message': 'Download started'}), 202
        except Exception as e:
            error_message = f"Error handling legacy send-url: {str(e)}"
            logging.error(error_message)
            return jsonify({'error': error_message}), 500

    @app.route('/handle-video-url', methods=['POST'])
    def handle_video_url_route():
        try:
            # Debug: Log raw request data
            logging.info(f"Raw request content type: {request.content_type}")
            logging.info(f"Raw request data length: {len(request.data) if request.data else 0}")
            
            data = request.json
            if data is None:
                logging.error("No JSON data received in request")
                return jsonify({'error': 'No JSON data received'}), 400
                
            logging.info(f"Received data keys: {list(data.keys())}")
            
            video_url = data.get('url')
            download_type = data.get('type', 'video')
            cookies = data.get('cookies', [])
            user_agent = data.get('userAgent', '')
            
            # Debug: Log cookies information  
            logging.info(f"Received cookies: {len(cookies)} cookies")
            if cookies:
                logging.info(f"First few cookies: {[{'name': c.get('name'), 'domain': c.get('domain')} for c in cookies[:3]]}")
                # Log total cookies size
                cookies_size = len(str(cookies))
                logging.info(f"Total cookies data size: {cookies_size} bytes")
            if user_agent:
                logging.info(f"User-Agent: {user_agent[:50]}...")
            
            logging.info(f"Video URL: {video_url}")
            logging.info(f"Download type: {download_type}")
            
            if not video_url:
                return jsonify({'error': 'No URL provided'}), 400
                
            # YouTube, TikTok, Instagram, X or Dailymotion (see sites.py)
            if not sites.is_supported_url(video_url):
                return jsonify({'error': 'Unsupported site'}), 400
            
            # Load current settings
            current_settings = load_settings()
            
            # Create sanitized version for logging (hide license key)
            settings_for_logging = current_settings.copy()
            if 'licenseKey' in settings_for_logging and settings_for_logging['licenseKey']:
                license_key = settings_for_logging['licenseKey']
                if len(license_key) > 8:
                    settings_for_logging['licenseKey'] = f"{license_key[:4]}...{license_key[-4:]}"
                else:
                    settings_for_logging['licenseKey'] = "****"
            
            logging.info(f"Current settings for download: {settings_for_logging}")
            
            active_key = download_key(video_url, download_type, data.get('currentTime'))
            if not begin_download(active_key):
                logging.info(f"Same download already in progress, ignoring duplicate request: {video_url}")
                return jsonify({'success': True, 'duplicate': True, 'message': 'Download already in progress'}), 202

            # Reset current download structure before starting new download
            reset_current_download()
            logging.info(f"Reset current_download structure before starting {download_type} download")
            
            # Emit start event to all connected clients
            socketio.emit('download_started', {'url': video_url})
            
            # IMPORTANT: Return response immediately to avoid "write() before start_response" error
            # Process download asynchronously in background thread
            def process_download_async():
                try:
                    # Check for clip parameters regardless of passed download_type
                    current_time = data.get('currentTime')
                    
                    # If currentTime is provided, treat as clip download
                    if current_time is not None:
                        # Ensure download_type is set to 'clip'
                        download_type_async = 'clip'
                        logging.info(f"Handling as clip download for time: {current_time}")

                        # Player time when trustworthy, else the URL's t=/start= param
                        current_time, time_source = resolve_clip_anchor_time(current_time, video_url)
                        logging.info(f"Clip anchor time: {current_time}s (source: {time_source})")
                        seconds_before = float(current_settings.get('secondsBefore', 15))
                        seconds_after = float(current_settings.get('secondsAfter', 15))

                        # Calculate clip start and end times
                        clip_start = max(0, current_time - seconds_before)
                        clip_end = current_time + seconds_after
                        
                        logging.info(f"Clip parameters: start={clip_start}, end={clip_end}, duration={clip_end-clip_start}")
                        
                        # Process the video with clip parameters
                        result = handle_video_url(
                            video_url=video_url, 
                            download_type='clip',  # Explicit clip type
                            current_download=current_download, 
                            socketio=socketio,
                            clip_start=clip_start,
                            clip_end=clip_end,
                            settings=current_settings,
                            cookies=cookies,
                            user_agent=user_agent
                        )
                    else:
                        # No clip parameters, process as regular video
                        logging.info(f"Handling as regular {download_type} download")
                        result = handle_video_url(
                            video_url=video_url, 
                            download_type=download_type, 
                            current_download=current_download, 
                            socketio=socketio,
                            settings=current_settings,
                            cookies=cookies,
                            user_agent=user_agent
                        )
                    
                    # Log result and notify client of errors
                    if 'error' in result:
                        logging.error(f"Download failed: {result['error']}")
                        # CRITICAL: Notify client of error so it doesn't stay stuck at 0%
                        socketio.emit('download-failed', {'message': result['error']})
                        socketio.emit('percentage', {'percentage': 'Erreur'})
                    else:
                        logging.info(f"Download completed successfully: {result.get('path', 'unknown')}")
                        
                except Exception as async_error:
                    error_message = f"Error in async download processing: {str(async_error)}"
                    logging.error(error_message, exc_info=True)
                    # CRITICAL: Notify client of error so it doesn't stay stuck
                    try:
                        socketio.emit('download-failed', {'message': error_message})
                        socketio.emit('percentage', {'percentage': 'Erreur'})
                    except Exception:
                        logging.error("Could not emit error to client")
                finally:
                    end_download(active_key)
            
            # Start download in background thread
            try:
                download_thread = threading.Thread(target=process_download_async, daemon=True)
                download_thread.start()
            except RuntimeError as thread_err:
                end_download(active_key)
                error_message = f"Could not start download thread: {str(thread_err)}"
                logging.error(error_message)
                socketio.emit('download-failed', {'message': error_message})
                return jsonify({'error': error_message}), 500

            # Return immediately with 202 Accepted status
            return jsonify({'success': True, 'message': 'Download started'}), 202

        except Exception as e:
            error_message = f"Error handling video URL: {str(e)}"
            logging.error(error_message, exc_info=True)
            return jsonify({'error': error_message}), 500

    @app.route('/update-sound-settings', methods=['POST'])
    def update_sound_settings():
        try:
            data = request.get_json()
            volume = data.get('volume', 30)
            sound_type = data.get('sound', 'default')
            
            # Save to settings file
            with open(settings['SETTINGS_FILE'], 'r') as f:
                current_settings = json.load(f)
            
            current_settings['notificationVolume'] = volume
            current_settings['notificationSound'] = sound_type
            
            with open(settings['SETTINGS_FILE'], 'w') as f:
                json.dump(current_settings, f, indent=4)
                
            # Update in-memory settings
            settings['notificationVolume'] = volume
            settings['notificationSound'] = sound_type
            
            return jsonify(success=True), 200
        except Exception as e:
            logging.error(f"Error updating sound settings: {e}")
            return jsonify(success=False, error=str(e)), 500

    @app.route('/test-sound', methods=['POST'])
    def test_sound():
        try:
            data = request.get_json()
            volume = data.get('volume', 30) / 100  # Convert to 0-1 range
            sound_type = data.get('sound', 'default')
            
            play_notification_sound(volume=volume, sound_type=sound_type)
            return jsonify(success=True), 200
        except Exception as e:
            logging.error(f"Error playing test sound: {e}")
            return jsonify(success=False, error=str(e)), 500

    @app.route('/available-sounds', methods=['GET'])
    def get_available_sounds():
        try:
            # Use the same logic as play_notification_sound() to find sounds
            if getattr(sys, 'frozen', False):
                # For PyInstaller, use _MEIPASS for bundled resources and executable directory for external resources
                bundle_path = getattr(sys, '_MEIPASS', os.path.dirname(sys.executable))
                exec_path = os.path.dirname(sys.executable)
            else:
                bundle_path = os.path.dirname(os.path.abspath(__file__))
                exec_path = bundle_path
            
            # Define possible sound directories (same as play_notification_sound)
            user_docs = os.path.expanduser('~/Documents')
            user_sounds_dir = os.path.join(user_docs, 'YoutubetoPremiere', 'sounds')
            
            sound_dirs = [
                user_sounds_dir,                                      # user Documents directory (highest priority)
                os.path.join(exec_path, '_internal', 'sounds'),       # PyInstaller _internal directory (macOS)
                os.path.join(exec_path, 'sounds'),                    # next to executable
                os.path.join(exec_path, 'exec', 'sounds'),            # in exec subdirectory  
                os.path.join(bundle_path, 'sounds'),                  # bundled sounds (_MEIPASS)
                os.path.join(bundle_path, '_internal', 'sounds'),     # bundled _internal sounds
                os.path.join(os.path.dirname(exec_path), 'sounds'),   # parent directory
                os.path.join(exec_path, 'app', 'sounds'),             # app subdirectory
                os.path.join(os.path.dirname(exec_path), 'app', 'sounds')  # parent app directory
            ]
            
            # Find first existing sounds directory and return its files
            for dir_path in sound_dirs:
                if os.path.exists(dir_path):
                    sound_files = [os.path.splitext(f)[0] for f in os.listdir(dir_path) 
                                 if f.lower().endswith(('.mp3', '.wav')) and f != '.gitkeep']
                    if sound_files:  # Only return if we found actual sound files
                        logging.info(f"Found {len(sound_files)} sound files in: {dir_path}")
                        return jsonify(sounds=sound_files)
            
            logging.warning(f"No sound files found in any directory: {sound_dirs}")
            return jsonify(sounds=[])
        except Exception as e:
            logging.error(f"Error getting available sounds: {e}")
            return jsonify(sounds=[])

    @app.route('/validate-license', methods=['POST'])
    def validate_license():
        try:
            data = request.get_json(silent=True) or {}
            # A key pasted from an e-mail often carries spaces or a line break
            license_key = str(data.get('licenseKey') or '').strip()

            if not license_key:
                return jsonify({'success': False, 'message': 'No license key provided'}), 400

            # Use secure API proxy for validation (no API keys exposed)
            logging.info("Validating license via secure API proxy...")
            
            response = requests.post(
                LICENSE_API_URL,
                json={'licenseKey': license_key},
                timeout=API_TIMEOUT,
                headers={'Content-Type': 'application/json'}
            )

            if response.ok:
                result = response.json()
                if result.get('success'):
                    save_license_key(license_key)
                    logging.info(f"License validated successfully via {result.get('provider', 'unknown')}")
                    return jsonify({'success': True, 'message': 'License validated successfully'})
                else:
                    logging.warning("License validation failed")
                    return jsonify({'success': False, 'message': result.get('message', 'Invalid license key')}), 400
            else:
                logging.error(f"License API returned error: {response.status_code}")
                return jsonify({'success': False, 'message': 'Unable to validate license. Please try again.'}), 500

        except requests.Timeout:
            logging.error('License validation timeout')
            return jsonify({'success': False, 'message': 'Validation timeout. Please check your internet connection.'}), 500
        except requests.RequestException as e:
            # No internet, a firewall/antivirus blocking the app, or a hosts
            # file entry: the key itself was never checked
            logging.error(f'License server unreachable: {e}')
            return jsonify({'success': False, 'message': (
                'Cannot reach the license server. Check your internet connection, and that '
                'no firewall, antivirus or hosts file blocks YoutubetoPremiere.')}), 502
        except Exception as e:
            logging.error(f'Error validating license: {e}')
            return jsonify({'success': False, 'message': 'Error validating license. Please try again.'}), 500

    @app.route('/check-license', methods=['GET'])
    def check_license():
        try:
            license_key = get_license_key()
            if not license_key:
                return jsonify({'isValid': False, 'message': 'No license key found'})

            # Check cache first - avoid repeated API calls
            now = time.time()
            if (license_cache['key'] == license_key and 
                license_cache['timestamp'] + LICENSE_CACHE_DURATION > now):
                logging.info(f"License validation served from cache (valid: {license_cache['is_valid']})")
                return jsonify({
                    'isValid': license_cache['is_valid'],
                    'message': 'License is valid (cached)' if license_cache['is_valid'] else 'Invalid license key (cached)'
                })

            # Cache miss or expired - validate with secure API proxy
            logging.info("License validation cache miss - calling secure API")
            
            response = requests.post(
                LICENSE_API_URL,
                json={'licenseKey': license_key},
                timeout=API_TIMEOUT,
                headers={'Content-Type': 'application/json'}
            )

            is_valid = False
            if response.ok:
                result = response.json()
                is_valid = result.get('success', False)
                logging.info(f"License validation via {result.get('provider', 'unknown')}: {is_valid}")

            # Update cache
            license_cache.update({
                'key': license_key,
                'is_valid': is_valid,
                'timestamp': now
            })
            
            logging.info(f"License validation completed and cached (valid: {is_valid})")
            
            if is_valid:
                return jsonify({'isValid': True, 'message': 'License is valid'})
            else:
                return jsonify({'isValid': False, 'message': 'Invalid license key'})

        except requests.Timeout:
            logging.error('License check timeout')
            return jsonify({'isValid': False, 'message': 'Validation timeout'})
        except Exception as e:
            logging.error(f'Error checking license: {e}')
            return jsonify({'isValid': False, 'message': str(e)})

    @app.route('/get-ip', methods=['GET'])
    def get_ip():
        """Kept for older panels. The server only listens on loopback now, so
        the address to use is always this one (it used to return the LAN IP)."""
        return jsonify({'ip': security.BIND_HOST})

    @app.route('/get-audio-languages', methods=['POST'])
    def get_audio_languages():
        try:
            data = request.get_json()
            video_url = data.get('url')
            
            if not video_url:
                return jsonify({'error': 'No URL provided'}), 400
                
            # Validate the URL is from YouTube
            if not validate_youtube_url(video_url):
                return jsonify({'error': 'Invalid YouTube URL'}), 400
            
            # Get available audio languages for this video
            languages = get_audio_language_options(video_url)
            return jsonify({'languages': languages}), 200
            
        except Exception as e:
            logging.error(f"Error getting audio languages: {e}")
            return jsonify({'error': str(e)}), 500

    # Process the request to get a download folder
    @socketio.on('project_path_response')
    def handle_project_path_response(data):
        try:
            raw_path = data.get('path') or ''
            project_path = os.path.normpath(raw_path) if raw_path else ''
            # Always feed the live tracker so an in-flight download can resolve
            # the CURRENTLY active project (set the event even on empty answers).
            update_current_project_path(project_path if (project_path and project_path != '.') else None)
            if project_path and project_path != '.':
                logging.info(f"Received project path from Premiere: {project_path}")

                try:
                    # NEVER persist the auto folder into settings['downloadPath'].
                    # An empty setting means "follow the active project", and writing
                    # a concrete path here would freeze downloads onto whichever
                    # project happened to be open. The folder is resolved per download
                    # by get_default_download_path() instead.
                    user_path = (load_settings().get('downloadPath', '') or '').strip()
                    # A stored path ending in our own auto folder name is not a
                    # user choice, it is one we generated next to some project.
                    # Reporting it here made the panel display, and then re-save,
                    # a folder belonging to a project that is no longer open.
                    looks_auto = user_path.replace('\\', '/').rstrip('/').endswith('YoutubeToPremiere_download')
                    if user_path and not looks_auto:
                        logging.info(f"Custom download path set ({user_path}) — keeping it")
                        effective_path = user_path
                    else:
                        effective_path = os.path.join(os.path.dirname(project_path),
                                                      'YoutubeToPremiere_download')
                        logging.info(f"No custom path — downloads follow current project: {effective_path}")

                    socketio.emit('project_path_result', {'success': True, 'path': effective_path})
                except Exception as e:
                    logging.error(f"Error resolving download folder: {str(e)}")
                    socketio.emit('project_path_result', {'error': f"Could not resolve download folder: {str(e)}"})
            else:
                logging.warning("Received empty project path from Premiere")
                socketio.emit('project_path_result', {'error': 'Empty project path received'})
        except Exception as e:
            logging.error(f"Error handling project path response: {str(e)}")
            socketio.emit('project_path_result', {'error': str(e)})

    @app.route('/open-logs-folder', methods=['POST'])
    def open_logs_folder():
        """Open the logs folder in the system file explorer"""
        try:
            # Get log directory from environment
            log_dir = os.environ.get('YTPP_LOG_DIR')
            if not log_dir or not os.path.exists(log_dir):
                return jsonify({
                    'success': False,
                    'error': 'Log directory not found'
                }), 404
            
            logging.info(f"Opening logs folder: {log_dir}")
            
            # Determine the command based on the operating system
            system = platform.system().lower()
            success = False
            error_messages = []
            
            if system == 'windows':
                # Windows: try multiple methods
                try:
                    # Method 1: Use os.startfile (most reliable on Windows)
                    os.startfile(log_dir)
                    success = True
                    logging.info("Successfully opened logs folder using os.startfile")
                except Exception as e:
                    error_messages.append(f"os.startfile failed: {str(e)}")
                    try:
                        # Method 2: Use explorer with /select flag (more reliable)
                        # Create a dummy file path to select in the directory
                        dummy_file = os.path.join(log_dir, "YoutubetoPremiere.log")
                        if os.path.exists(dummy_file):
                            subprocess.run(['explorer', '/select,', dummy_file], check=True)
                        else:
                            subprocess.run(['explorer', '/root,', log_dir], check=True)
                        success = True
                        logging.info("Successfully opened logs folder using explorer /select")
                    except Exception as e2:
                        error_messages.append(f"explorer /select failed: {str(e2)}")
                        try:
                            # Method 3: Use cmd to open explorer
                            subprocess.run(['cmd', '/c', 'start', '', log_dir], check=True)
                            success = True
                            logging.info("Successfully opened logs folder using cmd start")
                        except Exception as e3:
                            error_messages.append(f"cmd start failed: {str(e3)}")
                            
            elif system == 'darwin':
                # macOS: use open
                try:
                    subprocess.run(['open', log_dir], check=True)
                    success = True
                    logging.info("Successfully opened logs folder using open command")
                except Exception as e:
                    error_messages.append(f"open command failed: {str(e)}")
                    
            elif system == 'linux':
                # Linux: try common file managers
                file_managers = ['xdg-open', 'nautilus', 'dolphin', 'thunar', 'pcmanfm']
                for fm in file_managers:
                    try:
                        subprocess.run([fm, log_dir], check=True)
                        success = True
                        logging.info(f"Successfully opened logs folder using {fm}")
                        break
                    except Exception as e:
                        error_messages.append(f"{fm} failed: {str(e)}")
                        continue
            else:
                return jsonify({
                    'success': False,
                    'error': f'Unsupported operating system: {system}'
                }), 500
            
            if success:
                return jsonify({
                    'success': True,
                    'message': 'Logs folder opened successfully',
                    'path': log_dir
                })
            else:
                error_msg = f"All methods failed to open logs folder. Errors: {'; '.join(error_messages)}"
                logging.error(error_msg)
                return jsonify({
                    'success': False,
                    'error': error_msg
                }), 500
            
        except Exception as e:
            error_msg = f"Error opening logs folder: {str(e)}"
            logging.error(error_msg)
            return jsonify({
                'success': False,
                'error': error_msg
            }), 500

    @app.route('/open-sounds-folder', methods=['POST'])
    def open_sounds_folder_route():
        """Open the sounds folder in the system file explorer"""
        try:
            logging.info("Opening sounds folder...")
            
            # Call the utility function to open the sounds folder
            sounds_dir = open_sounds_folder()
            
            return jsonify({
                'success': True,
                'message': 'Sounds folder opened successfully',
                'path': sounds_dir
            })
            
        except Exception as e:
            error_msg = f"Error opening sounds folder: {str(e)}"
            logging.error(error_msg)
            return jsonify({
                'success': False,
                'error': error_msg
            }), 500

    @app.route('/set-youtube-cookies', methods=['POST'])
    def set_youtube_cookies():
        """Store YouTube cookies for authentication"""
        try:
            data = request.get_json()
            cookies = data.get('cookies', [])
            
            if not cookies:
                return jsonify({
                    'success': False,
                    'error': 'No cookies provided'
                }), 400
            
            # Store cookies in a temporary file for yt-dlp to use
            cookies_dir = os.path.join(os.environ.get('TEMP', tempfile.gettempdir()), 'YoutubetoPremiere')
            os.makedirs(cookies_dir, exist_ok=True)
            cookies_file = os.path.join(cookies_dir, 'youtube_cookies.txt')
            
            # Convert Chrome cookies to Netscape format for yt-dlp
            with open(cookies_file, 'w', encoding='utf-8') as f:
                f.write("# Netscape HTTP Cookie File\n")
                f.write("# This is a generated file! Do not edit.\n\n")
                
                for cookie in cookies:
                    # Convert Chrome cookie format to Netscape format
                    domain = cookie.get('domain', '')
                    flag = 'TRUE' if domain.startswith('.') else 'FALSE'
                    path = cookie.get('path', '/')
                    secure = 'TRUE' if cookie.get('secure', False) else 'FALSE'
                    expiration = str(int(cookie.get('expirationDate', 0)))
                    name = cookie.get('name', '')
                    value = cookie.get('value', '')
                    
                    # Skip problematic cookies that aren't needed for YouTube auth
                    problematic_cookies = [
                        'GMAIL_AT', 'COMPASS', '__utma', '__utmb', '__utmc', '__utmz', 'IDE', 'DV', 
                        'WML', 'GX', 'SMSV', 'ACCOUNT_CHOOSER', 'UULE', '__Host-GMAIL_SCH_GMN',
                        '__Host-GMAIL_SCH_GMS', '__Host-GMAIL_SCH_GML', '__Host-GMAIL_SCH',
                        '__Host-GAPS', '__Host-1PLSID', '__Host-3PLSID', '__Secure-DIVERSION_ID',
                        'LSOLH', '__Secure-ENID', 'OTZ', 'LSID', 'user_id', 'GEM'
                    ]
                    
                    # Skip problematic cookies and __Host-* cookies
                    if name.startswith('__Host-') or name in problematic_cookies:
                        continue
                    
                    # Only keep cookies from core YouTube/Google domains
                    allowed_domains = ['.youtube.com', 'www.youtube.com', 'youtube.com', 'm.youtube.com', '.google.com', 'accounts.google.com']
                    if domain not in allowed_domains:
                        continue
                    
                    # Write in Netscape format: domain flag path secure expiration name value
                    f.write(f"{domain}\t{flag}\t{path}\t{secure}\t{expiration}\t{name}\t{value}\n")
            
            logging.info(f"Stored {len(cookies)} YouTube cookies to {cookies_file}")
            
            # Update settings to mark cookies as connected
            current_settings = load_settings()
            current_settings['youtubeCookiesStatus'] = 'connected'
            save_settings(current_settings)
            
            return jsonify({
                'success': True,
                'message': f'Successfully stored {len(cookies)} cookies'
            })
            
        except Exception as e:
            error_msg = f"Error storing YouTube cookies: {str(e)}"
            logging.error(error_msg)
            return jsonify({
                'success': False,
                'error': error_msg
            }), 500

    @app.route('/clear-youtube-cookies', methods=['POST'])
    def clear_youtube_cookies():
        """Clear stored YouTube cookies"""
        try:
            cookies_dir = os.path.join(os.environ.get('TEMP', tempfile.gettempdir()), 'YoutubetoPremiere')
            cookies_file = os.path.join(cookies_dir, 'youtube_cookies.txt')
            
            if os.path.exists(cookies_file):
                os.remove(cookies_file)
                logging.info("Cleared YouTube cookies file")
            
            # Update settings to mark cookies as not connected
            current_settings = load_settings()
            current_settings['youtubeCookiesStatus'] = 'not_connected'
            save_settings(current_settings)
            
            return jsonify({
                'success': True,
                'message': 'YouTube cookies cleared successfully'
            })
            
        except Exception as e:
            error_msg = f"Error clearing YouTube cookies: {str(e)}"
            logging.error(error_msg)
            return jsonify({
                'success': False,
                'error': error_msg
            }), 500

    @app.route('/get-youtube-cookies-status', methods=['GET'])
    def get_youtube_cookies_status():
        """Get the current status of YouTube cookies"""
        try:
            cookies_dir = os.path.join(os.environ.get('TEMP', tempfile.gettempdir()), 'YoutubetoPremiere')
            cookies_file = os.path.join(cookies_dir, 'youtube_cookies.txt')
            
            has_cookies = os.path.exists(cookies_file) and os.path.getsize(cookies_file) > 0
            
            current_settings = load_settings()
            status = current_settings.get('youtubeCookiesStatus', 'not_connected')
            
            # Verify status matches file existence
            if has_cookies and status == 'not_connected':
                status = 'connected'
                current_settings['youtubeCookiesStatus'] = 'connected'
                save_settings(current_settings)
            elif not has_cookies and status == 'connected':
                status = 'not_connected'
                current_settings['youtubeCookiesStatus'] = 'not_connected'
                save_settings(current_settings)
            
            return jsonify({
                'status': status,
                'has_cookies_file': has_cookies,
            })
            
        except Exception as e:
            error_msg = f"Error getting YouTube cookies status: {str(e)}"
            logging.error(error_msg)
            return jsonify({
                'status': 'error',
                'error': error_msg
            }), 500


    


























































































