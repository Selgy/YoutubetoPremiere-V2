"""POST /validate-license: tell "key refused" apart from "license server unreachable"."""
import pytest
import requests


@pytest.fixture
def client(monkeypatch):
    from flask import Flask
    from flask_socketio import SocketIO
    import routes

    saved = []
    monkeypatch.setattr(routes, 'save_license_key', saved.append)
    app = Flask('license')
    sio = SocketIO(app, async_mode='threading')
    routes.register_routes(app, sio, {}, emit_fn=lambda *a, **k: None)
    c = app.test_client()
    c.saved = saved
    return c


class _Resp:
    ok = True

    def __init__(self, body):
        self._body = body

    def json(self):
        return self._body


def test_pasted_key_is_trimmed(client, monkeypatch):
    sent = []

    def fake_post(url, json=None, **kw):
        sent.append(json['licenseKey'])
        return _Resp({'success': True})

    monkeypatch.setattr(requests, 'post', fake_post)
    r = client.post('/validate-license', json={'licenseKey': '  ABCD-1234\n'})
    assert r.get_json()['success']
    assert sent == ['ABCD-1234'] and client.saved == ['ABCD-1234']


def test_unreachable_license_server_says_so(client, monkeypatch):
    def fail(*a, **k):
        raise requests.ConnectionError('blocked')

    monkeypatch.setattr(requests, 'post', fail)
    r = client.post('/validate-license', json={'licenseKey': 'ABCD'})
    assert r.status_code == 502
    assert 'Cannot reach the license server' in r.get_json()['message']
    assert client.saved == []


def test_blank_key_is_refused(client):
    r = client.post('/validate-license', json={'licenseKey': '   '})
    assert r.status_code == 400
