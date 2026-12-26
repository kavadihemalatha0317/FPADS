import os
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flask import Flask
from backend.deployment import configure_production

with patch.dict(os.environ, {'FPADS_PRODUCTION': '1', 'FPADS_HTTPS': '1',
        'FPADS_TRUSTED_HOSTS': 'fpads.example.edu', 'FPADS_TRUSTED_PROXY': '127.0.0.1'}):
    app = Flask(__name__)
    app.secret_key = 'test-only-secret-' * 4
    configure_production(app)
    @app.get('/')
    def home():
        return 'OK'
    client = app.test_client()
    base = 'http://fpads.example.edu'
    assert client.get('/', base_url=base).status_code == 426
    assert client.get('/', base_url=base, headers={'X-Forwarded-Proto':'https'},
        environ_overrides={'REMOTE_ADDR':'192.0.2.10'}).status_code == 426
    response = client.get('/', base_url=base, headers={'X-Forwarded-Proto':'https'},
        environ_overrides={'REMOTE_ADDR':'127.0.0.1'})
    assert response.status_code == 200 and 'Strict-Transport-Security' in response.headers
    assert client.get('/', base_url='https://wrong.example.edu').status_code == 400
    assert app.config['SESSION_COOKIE_SECURE']
print('Production HTTPS and trusted proxy checks passed.')
