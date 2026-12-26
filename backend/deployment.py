"""Opt-in production checks for deployment behind an institution-managed HTTPS proxy."""
import ipaddress
import os
import re
from werkzeug.middleware.proxy_fix import ProxyFix
from flask import request


def configure_production(app):
    if os.environ.get('FPADS_PRODUCTION') != '1':
        return
    if os.environ.get('FPADS_HTTPS') != '1':
        raise RuntimeError('Production requires FPADS_HTTPS=1.')
    if len(app.secret_key or '') < 32:
        raise RuntimeError('Production requires a unique FLASK_SECRET_KEY of at least 32 characters.')
    hosts = [host.strip() for host in os.environ.get('FPADS_TRUSTED_HOSTS', '').split(',') if host.strip()]
    if not hosts or any(not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?', host)
                        or '..' in host for host in hosts):
        raise RuntimeError('Set FPADS_TRUSTED_HOSTS to the exact public hostname(s).')
    try:
        proxy = ipaddress.ip_address(os.environ.get('FPADS_TRUSTED_PROXY', ''))
    except ValueError:
        raise RuntimeError('Set FPADS_TRUSTED_PROXY to the exact IP of the HTTPS proxy.') from None
    app.config.update(TRUSTED_HOSTS=hosts, SESSION_COOKIE_SECURE=True,
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax')
    original = app.wsgi_app
    forwarded = ProxyFix(original, x_for=1, x_proto=1, x_host=0, x_port=0, x_prefix=0)

    def trusted_proxy(environ, start_response):
        try:
            peer = ipaddress.ip_address(environ.get('REMOTE_ADDR', ''))
        except ValueError:
            peer = None
        return (forwarded if peer == proxy else original)(environ, start_response)

    app.wsgi_app = trusted_proxy

    @app.before_request
    def require_https():
        if not request.is_secure:
            return 'Use the college HTTPS address.', 426

    @app.after_request
    def security_headers(response):
        response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Referrer-Policy'] = 'same-origin'
        if request.endpoint != 'static':
            response.headers['Cache-Control'] = 'no-store'
        return response
