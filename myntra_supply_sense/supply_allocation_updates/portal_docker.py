import os
import requests
import json
from flask import Flask, Response, request, redirect, render_template, jsonify, session
from functools import wraps

# Configuration from environment variables
PORTAL_PORT = int(os.getenv('PORTAL_PORT', 6581))
FLASK_SECRET_KEY = os.getenv('FLASK_SECRET_KEY')
SESSION_LIFETIME = int(os.getenv('SESSION_LIFETIME', 86400))

# App configuration - now points to other containers
APPS = [
    {
        "id": "daily",
        "name": "Supply Update",
        "host": os.getenv('DAILY_APP_HOST', '127.0.0.1'),
        "port": int(os.getenv('DAILY_APP_PORT', 7744))
    },
    {
        "id": "monthly",
        "name": "Supply Ingestion",
        "host": os.getenv('MONTHLY_APP_HOST', '127.0.0.1'),
        "port": int(os.getenv('MONTHLY_APP_PORT', 8899))
    }
]

portal_app = Flask(__name__)
portal_app.secret_key = FLASK_SECRET_KEY
portal_app.config['SESSION_COOKIE_NAME'] = 'unified_portal_session'
portal_app.config['PERMANENT_SESSION_LIFETIME'] = SESSION_LIFETIME
portal_app.config['JSON_AS_ASCII'] = False
portal_app.config['JSONIFY_MIMETYPE'] = 'application/json; charset=utf-8'


# --- AUTHENTICATION ---
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'username' not in session or 'password' not in session:
            if request.is_json or request.path.startswith('/api/'):
                return jsonify({"error": "Authentication required"}), 401
            return redirect('/login')
        return f(*args, **kwargs)
    return decorated_function

    
@portal_app.route("/login", methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        data = request.get_json() or request.form
        username = data.get('username')
        password = data.get('password')
        
        if not username or not password:
            return jsonify({"success": False, "error": "Username and password required"}), 400
        
        session['username'] = username
        session['password'] = password
        session.permanent = True
        
        return jsonify({"success": True, "message": "Login successful"})

    return render_template('login.html')


@portal_app.route("/api/portal/credentials", methods=['GET'])
@login_required
def get_portal_credentials():
    """Endpoint that returns the current user's credentials stored in session."""
    return jsonify({
        "username": session.get('username', ''),
        "success": True
    })


@portal_app.route("/logout")
def logout():
    session.clear()
    return redirect('/login')


# --- MAIN PORTAL PAGE ---
@portal_app.route("/")
@login_required
def index():
    return render_template('index.html')


# --- API PROXY ROUTE ---
@portal_app.route("/api/<path:path>", methods=['GET', 'POST', 'PUT', 'DELETE'])
@login_required
def api_proxy(path):
    """Proxy API calls to the appropriate app with automatic credential injection"""
    referer = request.headers.get('Referer', '')
    
    # Determine target app from referer
    app_id = 'monthly'
    if '/proxy/daily' in referer:
        app_id = 'daily'
    elif '/proxy/monthly' in referer:
        app_id = 'monthly'
    
    app_info = next((a for a in APPS if a["id"] == app_id), None)
    if not app_info:
        return jsonify({"error": "App not found"}), 404

    target_url = f"http://{app_info['host']}:{app_info['port']}/api/{path}"
    if request.query_string:
        target_url += '?' + request.query_string.decode('utf-8', errors='replace')

    print(f"[PROXY] {request.method} /api/{path} -> {target_url}")

    try:
        request_data = request.get_data()
        
        headers_to_forward = {k: v for k, v in request.headers if k.lower() not in ['host', 'referer']}
        
        # Inject credentials for JSON requests
        if request.content_type and 'application/json' in request.content_type:
            try:
                data = request.get_json() or {}
                data.setdefault('username', session.get('username'))
                data.setdefault('password', session.get('password'))
                request_data = json.dumps(data).encode('utf-8')
            except Exception as e:
                print(f"[PROXY] Error processing JSON data: {e}")
        
        resp = requests.request(
            method=request.method,
            url=target_url,
            headers=headers_to_forward,
            data=request_data,
            cookies=request.cookies,
            allow_redirects=False,
            timeout=1200
        )

        print(f"[PROXY] Response: {resp.status_code}")
        resp.encoding = 'utf-8'

        if resp.headers.get("Content-Type", "").startswith("application/json"):
            try:
                json_data = resp.json()
                response = jsonify(json_data)
                response.headers['Content-Type'] = 'application/json; charset=utf-8'
                return response, resp.status_code
            except Exception as e:
                print(f"[PROXY] Error parsing JSON response: {e}")
                return Response(
                    resp.content, resp.status_code, 
                    content_type='application/json; charset=utf-8'
                )
        else:
            excluded = ['content-encoding', 'content-length', 'transfer-encoding', 'connection']
            headers = [(k, v) for k, v in resp.raw.headers.items() if k.lower() not in excluded]
            return Response(resp.content, resp.status_code, headers)

    except requests.exceptions.Timeout:
        return jsonify({"error": "Request timeout - operation took longer than 20 minutes"}), 504
    except requests.exceptions.ConnectionError as e:
        return jsonify({"error": f"Cannot connect to {app_info['name']}. Is the service running?"}), 502
    except Exception as e:
        return jsonify({"error": f"Error connecting to {app_info['name']}: {str(e)}"}), 502


@portal_app.route("/proxy/<app_id>", defaults={'path': ''}, methods=['GET', 'POST', 'PUT', 'DELETE'])
@portal_app.route("/proxy/<app_id>/<path:path>", methods=['GET', 'POST', 'PUT', 'DELETE'])
@login_required
def proxy(app_id, path):
    """Proxy requests to backend apps with enhanced automatic credential injection"""
    app_info = next((a for a in APPS if a["id"] == app_id), None)
    if not app_info:
        return jsonify({"error": "App not found"}), 404

    target_url = f"http://{app_info['host']}:{app_info['port']}/{path}"
    if request.query_string:
        target_url += '?' + request.query_string.decode('utf-8', errors='replace')

    try:
        headers_to_forward = {k: v for k, v in request.headers if k.lower() not in ['host', 'if-none-match', 'if-modified-since']}
        
        if request.content_type and 'application/json' in request.content_type:
            headers_to_forward['Content-Type'] = 'application/json; charset=utf-8'
        
        resp = requests.request(
            method=request.method,
            url=target_url,
            headers=headers_to_forward,
            data=request.get_data(),
            cookies=request.cookies,
            allow_redirects=False,
        )

        resp.encoding = 'utf-8'

        if 'text/html' in resp.headers.get("Content-Type", ""):
            html_content = resp.text
            username = session.get('username', '').replace("'", "\\'").replace('"', '\\"')
            password = session.get('password', '').replace("'", "\\'").replace('"', '\\"')
            
            inject_script = f"""
            <script>
                (function() {{
                    if (window.__portalAutoLoginExecuted && window.__portalAutoLoginUrl === window.location.href) {{
                        return;
                    }}
                    window.__portalAutoLoginExecuted = true;
                    window.__portalAutoLoginUrl = window.location.href;
                    
                    const portalCredentials = {{
                        username: '{username}',
                        password: '{password}'
                    }};
                    
                    function autoFillAndSubmit() {{
                        const usernameSelectors = [
                            '#loginUsername', '#username', 
                            'input[name="username"]', 'input[type="email"]'
                        ];
                        const passwordSelectors = [
                            '#loginPassword', '#password',
                            'input[name="password"]', 'input[type="password"]'
                        ];
                        
                        let usernameInput = null, passwordInput = null;
                        
                        for (let selector of usernameSelectors) {{
                            usernameInput = document.querySelector(selector);
                            if (usernameInput) break;
                        }}
                        for (let selector of passwordSelectors) {{
                            passwordInput = document.querySelector(selector);
                            if (passwordInput) break;
                        }}
                        
                        if (usernameInput && passwordInput) {{
                            usernameInput.value = portalCredentials.username;
                            passwordInput.value = portalCredentials.password;
                            
                            ['input', 'change', 'blur'].forEach(event => {{
                                usernameInput.dispatchEvent(new Event(event, {{ bubbles: true }}));
                                passwordInput.dispatchEvent(new Event(event, {{ bubbles: true }}));
                            }});
                            
                            setTimeout(() => {{
                                const submitBtn = document.querySelector(
                                    'button[type="submit"], button[id="loginButton"]'
                                );
                                if (submitBtn) {{
                                    window.__portalAutoLoginSubmitted = true;
                                    submitBtn.click();
                                }} else {{
                                    const form = document.querySelector('form');
                                    if (form) {{
                                        window.__portalAutoLoginSubmitted = true;
                                        form.submit();
                                    }}
                                }}
                            }}, 300);
                            return true;
                        }}
                        return false;
                    }}
                    
                    if (document.readyState === 'loading') {{
                        document.addEventListener('DOMContentLoaded', autoFillAndSubmit);
                    }} else {{
                        autoFillAndSubmit();
                    }}
                    
                    let retries = 0;
                    const retryInterval = setInterval(() => {{
                        if (retries >= 5 || window.__portalAutoLoginSubmitted) {{
                            clearInterval(retryInterval);
                            return;
                        }}
                        autoFillAndSubmit();
                        retries++;
                    }}, 800);
                }})();
            </script>
            </body>
            """
            
            html_content = html_content.replace('</body>', inject_script)
            
            response_headers = [(k, v) for k, v in resp.headers.items() if k.lower() not in ['etag', 'last-modified']]
            response_headers.extend([
                ('Cache-Control', 'no-cache, no-store, must-revalidate'),
                ('Pragma', 'no-cache'),
                ('Expires', '0')
            ])
            
            return Response(html_content, resp.status_code, headers=response_headers)

        if resp.headers.get("Content-Type", "").startswith("application/json"):
            try:
                response = jsonify(resp.json())
                response.headers['Content-Type'] = 'application/json; charset=utf-8'
                response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
                return response, resp.status_code
            except:
                return Response(resp.content, resp.status_code, content_type='application/json; charset=utf-8')
        
        if resp.is_redirect:
            loc = resp.headers.get("Location", "").replace(
                f"http://{app_info['host']}:{app_info['port']}", 
                f"/proxy/{app_id}"
            )
            return redirect(loc, code=resp.status_code)
        
        excluded = ['content-encoding', 'content-length', 'transfer-encoding', 'connection', 'etag', 'last-modified']
        headers = [(k, v) for k, v in resp.raw.headers.items() if k.lower() not in excluded]
        headers.append(('Cache-Control', 'no-cache, no-store, must-revalidate'))
        return Response(resp.content, resp.status_code, headers)

    except requests.exceptions.Timeout:
        return jsonify({"error": "Request timeout"}), 504
    except requests.exceptions.ConnectionError:
        return jsonify({"error": f"Cannot connect to {app_info['name']}"}), 502
    except Exception as e:
        print(f"[PROXY] Error: {e}")
        return jsonify({"error": f"Error: {str(e)}"}), 502


@portal_app.route("/health")
def health():
    """Health check endpoint"""
    return jsonify({"status": "healthy"}), 200


if __name__ == "__main__":
    print(f"Starting portal on port {PORTAL_PORT}")
    portal_app.run(port=PORTAL_PORT, debug=False, threaded=True, host='0.0.0.0')
