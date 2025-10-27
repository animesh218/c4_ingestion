import os
import sys
import subprocess
import threading
import time
import signal
import requests
import json
from queue import Queue
from flask import Flask, Response, request, redirect, render_template, jsonify, session
from functools import wraps

PORTAL_PORT = 6581
APPS = [
    {
        "id": "daily",
        "name": "Supply Update",
        "path": "Daily_Ingestion",
        "script": "app.py",
        "port": 7744
    },
    {
        "id": "monthly",
        "name": "Supply Ingestion",
        "path": "Monthly_Ingestion",
        "script": "api.py",
        "port": 8899
    }
]

portal_app = Flask(__name__)
# portal_app.secret_key = 'change-this-secret-key-in-production-xyz123'  # CHANGE THIS!
portal_app.config['SESSION_COOKIE_NAME'] = 'unified_portal_session'
portal_app.config['PERMANENT_SESSION_LIFETIME'] = 86400  # 24 hours
portal_app.config['JSON_AS_ASCII'] = False
portal_app.config['JSONIFY_MIMETYPE'] = 'application/json; charset=utf-8'

log_queues = {a["id"]: Queue() for a in APPS}
processes = []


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
        
        # Store credentials in session
        session['username'] = username
        session['password'] = password
        session.permanent = True
        
        return jsonify({"success": True, "message": "Login successful"})

    # Render the login page from the template file
    return render_template('login.html')


@portal_app.route("/api/portal/credentials", methods=['GET'])
@login_required
def get_portal_credentials():
    """
    Endpoint that returns the current user's credentials stored in session.
    This allows the portal to share credentials with proxied pages for auto-login.
    """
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
    # Render the main portal page from the template file
    return render_template('index.html')


# --- API PROXY ROUTE ---
@portal_app.route("/api/<path:path>", methods=['GET', 'POST', 'PUT', 'DELETE'])
@login_required
def api_proxy(path):
    """Proxy API calls to the appropriate app with automatic credential injection"""
    referer = request.headers.get('Referer', '')
    
    # Determine target app from referer
    app_id = 'monthly'  # default
    if '/proxy/daily' in referer:
        app_id = 'daily'
    elif '/proxy/monthly' in referer:
        app_id = 'monthly'
    
    app_info = next((a for a in APPS if a["id"] == app_id), None)
    if not app_info:
        return jsonify({"error": "App not found"}), 404

    target_url = f"http://127.0.0.1:{app_info['port']}/api/{path}"
    if request.query_string:
        target_url += '?' + request.query_string.decode('utf-8', errors='replace')

    print(f"[PROXY] {request.method} /api/{path} -> {target_url}")

    try:
        request_data = request.get_data()
        
        # Prepare headers
        headers_to_forward = {k: v for k, v in request.headers if k.lower() not in ['host', 'referer']}
        
        # Inject credentials for JSON requests
        if request.content_type and 'application/json' in request.content_type:
            try:
                data = request.get_json() or {}
                # Add credentials from session if not present
                data.setdefault('username', session.get('username'))
                data.setdefault('password', session.get('password'))
                request_data = json.dumps(data).encode('utf-8')
            except Exception as e:
                print(f"[PROXY] Error processing JSON data for API proxy: {e}")
                pass
        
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

    target_url = f"http://127.0.0.1:{app_info['port']}/{path}"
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
            
            # Enhanced auto-login script with immediate execution
            inject_script = f"""
            <script>
                // Immediate auto-login injection (runs before other scripts)
                (function() {{
                    // Check if we've already attempted auto-login on this URL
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
                        // Try all possible selectors for username and password fields
                        const usernameSelectors = [
                            '#loginUsername',
                            '#username', 
                            'input[name="username"]',
                            'input[id="loginUsername"]',
                            'input[type="email"]'
                        ];
                        
                        const passwordSelectors = [
                            '#loginPassword',
                            '#password',
                            'input[name="password"]',
                            'input[id="loginPassword"]',
                            'input[type="password"]'
                        ];
                        
                        let usernameInput = null;
                        let passwordInput = null;
                        
                        // Find username input
                        for (let selector of usernameSelectors) {{
                            usernameInput = document.querySelector(selector);
                            if (usernameInput) break;
                        }}
                        
                        // Find password input
                        for (let selector of passwordSelectors) {{
                            passwordInput = document.querySelector(selector);
                            if (passwordInput) break;
                        }}
                        
                        if (usernameInput && passwordInput) {{
                            console.log('[Portal Auto-Login] Found input fields, filling credentials...');
                            
                            // Set values
                            usernameInput.value = portalCredentials.username;
                            passwordInput.value = portalCredentials.password;
                            
                            // Trigger all possible events
                            ['input', 'change', 'blur', 'focus'].forEach(event => {{
                                usernameInput.dispatchEvent(new Event(event, {{ bubbles: true }}));
                                passwordInput.dispatchEvent(new Event(event, {{ bubbles: true }}));
                            }});
                            
                            console.log('[Portal Auto-Login] Credentials filled. Submitting...');
                            
                            // Try to submit
                            setTimeout(() => {{
                                const submitBtn = document.querySelector(
                                    'button[type="submit"], button[id="loginButton"], button[onclick*="login"], button[onclick*="handleLogin"]'
                                );
                                
                                if (submitBtn) {{
                                    console.log('[Portal Auto-Login] Clicking submit button');
                                    window.__portalAutoLoginSubmitted = true;
                                    submitBtn.click();
                                }} else {{
                                    const form = document.querySelector('form');
                                    if (form) {{
                                        console.log('[Portal Auto-Login] Submitting form');
                                        window.__portalAutoLoginSubmitted = true;
                                        form.submit();
                                    }}
                                }}
                            }}, 300);
                            
                            return true;
                        }} else {{
                            console.log('[Portal Auto-Login] Could not find input fields');
                        }}
                        return false;
                    }}
                    
                    // Try immediately
                    if (document.readyState === 'loading') {{
                        // Document still loading
                        document.addEventListener('DOMContentLoaded', autoFillAndSubmit);
                        // Also try on interactive state
                        document.addEventListener('readystatechange', () => {{
                            if (document.readyState === 'interactive') {{
                                autoFillAndSubmit();
                            }}
                        }});
                    }} else {{
                        // Document already loaded
                        autoFillAndSubmit();
                    }}
                    
                    // Retry multiple times in case form renders dynamically
                    let retries = 0;
                    const retryInterval = setInterval(() => {{
                        if (retries >= 5) {{
                            clearInterval(retryInterval);
                            return;
                        }}
                        // Only retry if we haven't already submitted
                        if (!window.__portalAutoLoginSubmitted) {{
                            autoFillAndSubmit();
                        }} else {{
                            clearInterval(retryInterval);
                        }}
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
            loc = resp.headers.get("Location", "").replace(f"http://127.0.0.1:{app_info['port']}", f"/proxy/{app_id}")
            return redirect(loc, code=resp.status_code)
        
        excluded = ['content-encoding', 'content-length', 'transfer-encoding', 'connection', 'etag', 'last-modified']
        headers = [(k, v) for k, v in resp.raw.headers.items() if k.lower() not in excluded]
        headers.append(('Cache-Control', 'no-cache, no-store, must-revalidate'))
        return Response(resp.content, resp.status_code, headers)

    except requests.exceptions.Timeout:
        return jsonify({"error": "Request timeout - operation took longer than 20 minutes"}), 504
    except requests.exceptions.ConnectionError as e:
        return jsonify({"error": f"Cannot connect to {app_info['name']}. Is the service running?"}), 502
    except Exception as e:
        print(f"[PROXY] Error: {e}")
        return jsonify({"error": f"Error connecting to {app_info['name']}: {str(e)}"}), 502

def log_reader(process, app_id):
    """Reads and logs output from subprocesses with proper Unicode handling"""
    try:
        for line in iter(process.stdout.readline, ''):
            if line.strip():
                line_stripped = line.strip()
                try:
                    print(f"[{app_id.upper()}] {line_stripped}")
                except UnicodeEncodeError:
                    safe_line = line_stripped.encode('utf-8', errors='replace').decode('utf-8', errors='replace')
                    print(f"[{app_id.upper()}] {safe_line}")
                log_queues[app_id].put(line_stripped)
    except Exception as e:
        print(f"[ERROR] Log reader error for {app_id}: {e}")


def start_app(app_info):
    """Start each sub-application in a subprocess"""
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    env['LANG'] = 'en_US.UTF-8'
    env['LC_ALL'] = 'en_US.UTF-8'
    
    script_path = os.path.join(app_info["path"], app_info["script"])
    
    if not os.path.exists(script_path):
        print(f"[ERROR] {script_path} not found")
        return None

    print(f"[START] Launching {app_info['name']} from {app_info['path']}...")
    
    try:
        process = subprocess.Popen(
            [sys.executable, '-u', app_info["script"]],
            cwd=app_info["path"], 
            env=env,
            stdout=subprocess.PIPE, 
            stderr=subprocess.STDOUT,
            text=True,
            encoding='utf-8',
            errors='replace',
            bufsize=1
        )
        threading.Thread(target=log_reader, args=(process, app_info["id"]), daemon=True).start()
        print(f"[SUCCESS] {app_info['name']} started on port {app_info['port']}")
        return process
    except Exception as e:
        print(f"[ERROR] Failed to start {app_info['name']}: {e}")
        return None

def start_all():
    """Start all configured apps"""
    print("\n" + "="*60)
    print("STARTING ALL APPLICATIONS")
    print("="*60 + "\n")
    
    for info in APPS:
        p = start_app(info)
        if p:
            processes.append(p)
            time.sleep(3)
        else:
            print(f"[WARNING] Failed to start {info['name']}")
    
    print("\n" + "="*60)
    print("ALL APPLICATIONS STARTED")
    print("="*60 + "\n")


def stop_all():
    """Terminate all running apps on exit"""
    print("\n" + "="*60)
    print("STOPPING ALL APPLICATIONS")
    print("="*60)
    
    for p in processes:
        try:
            p.terminate()
            print(f"[STOP] Terminating process {p.pid}")
        except Exception as e:
            print(f"[ERROR] Failed to terminate process: {e}")
    
    for p in processes:
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            print(f"[FORCE] Force killing process {p.pid}")
            p.kill()
        except Exception as e:
            print(f"[ERROR] Error during process cleanup: {e}")
    
    print("="*60)
    print("ALL APPLICATIONS STOPPED")
    print("="*60 + "\n")


def check_app_health():
    """Check if all apps are running properly"""
    print("\n[HEALTH CHECK] Checking application status...")
    
    for app_info in APPS:
        try:
            response = requests.get(f"http://127.0.0.1:{app_info['port']}/", timeout=2)
            if response.status_code in [200, 404]:
                print(f"[HEALTH] ✓ {app_info['name']} is responding on port {app_info['port']}")
            else:
                print(f"[HEALTH] ⚠ {app_info['name']} returned status {response.status_code}")
        except requests.exceptions.RequestException as e:
            print(f"[HEALTH] ✗ {app_info['name']} is not responding: {e}")


if __name__ == "__main__":
    if sys.platform == 'win32':
        import locale
        if sys.stdout.encoding != 'utf-8':
            sys.stdout.reconfigure(encoding='utf-8')
        if sys.stderr.encoding != 'utf-8':
            sys.stderr.reconfigure(encoding='utf-8')
    
    def handle_sig(sig, frame):
        print("\n[SIGNAL] Received shutdown signal")
        stop_all()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_sig)
    signal.signal(signal.SIGTERM, handle_sig)

    print("\n" + "="*60)
    print("UNIFIED INGESTION PORTAL")
    print("="*60)
    print(f"Portal Port: {PORTAL_PORT}")
    print(f"Applications to start: {len(APPS)}")
    for app in APPS:
        print(f"  - {app['name']}: {app['path']}/{app['script']} on port {app['port']}")
    print("="*60 + "\n")

    threading.Thread(target=start_all, daemon=True).start()
    
    print("[WAIT] Waiting for applications to start (8 seconds)...")
    time.sleep(8)
    
    check_app_health()

    print("\n" + "="*60)
    print("PORTAL READY")
    print("="*60)
    print(f"\n>> Access the portal at: http://127.0.0.1:{PORTAL_PORT}")
    print(f">> Press Ctrl+C to stop all servers")
    print("="*60 + "\n")

    try:
        portal_app.run(port=PORTAL_PORT, debug=False, threaded=True, host='0.0.0.0')
    except Exception as e:
        print(f"\n[ERROR] Portal failed to start: {e}")
        stop_all()
        sys.exit(1)
