// background.js - Firefox version

// Debug: Version check
console.log('YTP: Background script loaded - version ' + chrome.runtime.getManifest().version);

// Firefox compatibility layer
const extensionAPI = typeof browser !== 'undefined' ? browser : chrome;

// Handle messages from content scripts
extensionAPI.runtime.onMessage.addListener((message, sender, sendResponse) => {
    // Not the whole message: it can hold cookies
    console.log('YTP: Background script received message:', message.type);
    
    // TikTok, Instagram, X, Dailymotion: that site's cookies, so yt-dlp sees
    // what the logged-in user sees (Instagram serves no sound otherwise)
    if (message.type === 'GET_SITE_COOKIES') {
        const domains = (self.YTP_SITE_DOMAINS || {})[message.site];
        if (!domains || message.site === 'youtube') {
            sendResponse({ cookies: [] });
            return true;
        }
        const storeId = sender && sender.tab ? sender.tab.cookieStoreId : undefined;
        Promise.all(domains.map(domain =>
            extensionAPI.cookies.getAll(storeId ? { domain, storeId } : { domain }).catch(() => [])
        )).then(lists => {
            const cookies = lists.flat().map(c => ({
                name: c.name, value: c.value, domain: c.domain, path: c.path,
                secure: c.secure, httpOnly: c.httpOnly, expirationDate: c.expirationDate,
            }));
            console.log(`YTP: ${cookies.length} ${message.site} cookies for the server`);
            sendResponse({ cookies });
        });
        return true;
    }

    if (message.type === 'GET_YOUTUBE_COOKIES') {
        console.log('YTP: Processing GET_YOUTUBE_COOKIES request');
        
        // Get YouTube cookies
        getYouTubeCookies().then(cookies => {
            console.log('YTP: Successfully retrieved cookies:', cookies.length);
            sendResponse({ cookies: cookies });
        }).catch(error => {
            console.error('YTP: Error getting cookies:', error);
            sendResponse({ cookies: [], error: error.message });
        });
        return true; // Keep the message channel open for async response
    }
    
    // Handle generic localhost fetch requests from content scripts
    if (message.type === 'FETCH_LOCALHOST') {
        console.log('YTP: Processing FETCH_LOCALHOST request:', message.url);
        // A path on the local server only: '@host' or '//host' would leave it
        if (typeof message.url !== 'string' || !/^\/[A-Za-z0-9_\-\/?=&.%]*$/.test(message.url)) {
            sendResponse({ success: false, ok: false, status: 400, error: 'Invalid local path' });
            return true;
        }
        const fetchOptions = message.options || { method: 'GET' };
        const timeout = message.timeout || 5000;
        
        // Create AbortController for timeout (more compatible than AbortSignal.timeout)
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), timeout);
        
        fetch(`http://localhost:17845${message.url}`, {
            ...fetchOptions,
            signal: controller.signal
        })
        .then(async response => {
            clearTimeout(timeoutId);
            const contentType = response.headers.get('content-type');
            let data;
            
            if (contentType && contentType.includes('application/json')) {
                data = await response.json();
            } else {
                data = await response.text();
            }
            
            sendResponse({ 
                success: response.ok, 
                status: response.status,
                data: data,
                ok: response.ok
            });
        })
        .catch(error => {
            clearTimeout(timeoutId);
            console.log('YTP: Localhost fetch failed:', error.message);
            sendResponse({ 
                success: false, 
                error: error.message,
                ok: false,
                status: error.name === 'AbortError' ? 408 : 500
            });
        });
        return true; // Keep message channel open for async response
    }
});

// Function to get YouTube cookies with advanced extraction
async function getYouTubeCookies() {
    try {
        console.log('YTP: Starting comprehensive cookie extraction...');
        
        // Get cookies from all YouTube-related domains with specific patterns
        const domains = [
            '.youtube.com',
            'www.youtube.com', 
            'youtube.com',
            'm.youtube.com',
            '.google.com',
            'accounts.google.com',
            '.googleapis.com',
            'myaccount.google.com',
            'play.google.com'
        ];
        
        let allCookies = [];
        
        // Extract cookies from each domain
        for (const domain of domains) {
            try {
                const domainCookies = await extensionAPI.cookies.getAll({ domain });
                
                // Also try with URL-based extraction for better results
                try {
                    const urlCookies = await extensionAPI.cookies.getAll({ 
                        url: `https://${domain.replace('.', '')}` 
                    });
                    domainCookies.push(...urlCookies);
                } catch (e) {
                    console.debug(`YTP: URL-based extraction failed for ${domain}:`, e);
                }
                
                allCookies.push(...domainCookies);
                console.log(`YTP: Retrieved ${domainCookies.length} cookies from ${domain}`);
                
                // Log specific auth cookies for this domain
                const domainAuthCookies = domainCookies.filter(cookie => 
                    ['SAPISID', 'APISID', 'HSID', 'SSID', 'LOGIN_INFO', '__Secure-3PAPISID', '__Secure-3PSID', 'SID', '__Secure-1PAPISID', '__Secure-1PSID'].includes(cookie.name)
                );
                if (domainAuthCookies.length > 0) {
                    console.log(`YTP: Found ${domainAuthCookies.length} auth cookies on ${domain}:`, 
                        domainAuthCookies.map(c => c.name).join(', '));
                }
                
            } catch (error) {
                console.warn(`YTP: Could not get cookies from ${domain}:`, error);
            }
        }
        
        // Try to get cookies from the current YouTube tab if available
        try {
            const tabs = await extensionAPI.tabs.query({ active: true, currentWindow: true });
            if (tabs[0] && tabs[0].url && tabs[0].url.includes('youtube.com')) {
                const tabCookies = await extensionAPI.cookies.getAll({ url: tabs[0].url });
                allCookies.push(...tabCookies);
                console.log(`YTP: Retrieved ${tabCookies.length} cookies from current YouTube tab`);
            }
        } catch (error) {
            console.debug('YTP: Could not get cookies from current tab:', error);
        }
        
        // Deduplicate cookies by name and domain, keeping the most recent
        const cookieMap = new Map();
        allCookies.forEach(cookie => {
            const key = `${cookie.name}:${cookie.domain}`;
            const existing = cookieMap.get(key);
            if (!existing || (cookie.expirationDate && (!existing.expirationDate || cookie.expirationDate > existing.expirationDate))) {
                cookieMap.set(key, cookie);
            }
        });
        
        const uniqueCookies = Array.from(cookieMap.values());
        
        // Filter and analyze authentication cookies
        const authCookieNames = [
            'SAPISID', 'APISID', 'HSID', 'SSID', 'SID', 'LOGIN_INFO',
            '__Secure-1PAPISID', '__Secure-1PSID', '__Secure-1PSIDCC', '__Secure-1PSIDTS',
            '__Secure-3PAPISID', '__Secure-3PSID', '__Secure-3PSIDCC', '__Secure-3PSIDTS',
            'SIDCC', 'NID', '__Secure-ROLLOUT_TOKEN'
        ];
        
        const authCookies = uniqueCookies.filter(cookie => 
            authCookieNames.includes(cookie.name)
        );
        
        // Sort auth cookies by importance
        const authCookiesSorted = authCookies.sort((a, b) => {
            const importance = {
                'LOGIN_INFO': 10,
                '__Secure-3PAPISID': 9,
                '__Secure-3PSID': 8,
                'SAPISID': 7,
                'APISID': 6,
                'SID': 5,
                'HSID': 4,
                'SSID': 3
            };
            return (importance[b.name] || 0) - (importance[a.name] || 0);
        });
        
        console.log(`YTP: Total unique cookies: ${uniqueCookies.length}`);
        console.log(`YTP: Authentication cookies found: ${authCookies.length}`);
        
        // Log authentication cookies with detailed info
        authCookiesSorted.forEach(cookie => {
            const expiry = cookie.expirationDate ? new Date(cookie.expirationDate * 1000).toISOString() : 'Session';
            console.log(`YTP: 🔑 ${cookie.name} (${cookie.domain}) [expires: ${expiry}]`);
        });
        
        // Check authentication status
        const hasLoginInfo = authCookies.some(c => c.name === 'LOGIN_INFO');
        const hasSecureAuth = authCookies.some(c => c.name === '__Secure-3PAPISID');
        const hasSapisid = authCookies.some(c => c.name === 'SAPISID');
        
        if (!hasLoginInfo && !hasSecureAuth && !hasSapisid) {
            console.warn('🚨 YTP: Critical authentication cookies missing! User likely not logged in.');
        } else if (hasLoginInfo && hasSecureAuth) {
            console.log('✅ YTP: Full authentication detected - should handle age-restricted content.');
        } else {
            console.log('⚠️ YTP: Partial authentication detected - may have issues with age-restricted content.');
        }
        
        // Return cookies sorted by importance (auth cookies first)
        const otherCookies = uniqueCookies.filter(cookie => !authCookieNames.includes(cookie.name));
        return [...authCookiesSorted, ...otherCookies];
        
    } catch (error) {
        console.error('YTP: Error retrieving YouTube cookies:', error);
        return [];
    }
}























































































