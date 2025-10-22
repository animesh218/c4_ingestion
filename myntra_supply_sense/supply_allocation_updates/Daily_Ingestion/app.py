import requests
import json
import ast
import html
import os
import io
import csv
import traceback
from flask import Flask, jsonify, request, render_template
from flask_cors import CORS
from bs4 import BeautifulSoup
from urllib.parse import quote
from datetime import datetime
from dotenv import load_dotenv

load_dotenv()

# Configuration from environment variables
BASE_URL = os.getenv("DAILY_BASE_URL", "")
LOGIN_URL = f"{BASE_URL}/report_builder/api/api-auth/login/"
TOKEN_URL = f"{BASE_URL}/o/token/"
PROPERTY_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=property&start=0&length=1000"
EVENT_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=event&start=0&length=1000"
BU_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=bu&start=0&length=1000"
PAGE_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=page&start=0&length=1000"
ADD_ENTITY_URL = f"{BASE_URL}/admin/sdms/genericmeta/add/"
INGESTION_URL = f"{BASE_URL}/core/genericDataIngestion/?data_file"

app = Flask(__name__)
# CORS(app)

CORS(app, resources={
    r"/api/*": {
        "origins": ["http://localhost:6581", "http://127.0.0.1:6581"],
        "methods": ["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        "allow_headers": ["Content-Type", "Authorization"],
        "supports_credentials": True
    }
})

# --- HELPER FUNCTIONS ---

def get_bearer_token(username, password):
    """Get OAuth Bearer token for API authentication"""
    payload = {
        "username": username,
        "password": password,
        "grant_type": "password",
        "client_id": "voiro"
    }
    
    headers = {
        'Content-Type': 'application/json',
        'Accept': 'application/json, text/plain, */*',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
        'Origin': BASE_URL,
        'Referer': f'{BASE_URL}/phoenix/systems/login?returnUrl=%2Ftools%2FsupplyCenter'
    }
    
    try:
        print(f"Getting Bearer token for: {username}")
        response = requests.post(TOKEN_URL, json=payload, headers=headers, timeout=60)
        response.raise_for_status()
        token_data = response.json()
        access_token = token_data.get('access_token')
        if not access_token:
            raise RuntimeError("No access token in response")
        print("Bearer token obtained successfully")
        return access_token
    except requests.exceptions.RequestException as e:
        print(f"Failed to get Bearer token: {e}")
        raise RuntimeError(f"Token request failed: {e}")

def create_authenticated_session(username, password):
    """Create an authenticated session using username and password"""
    session = requests.Session()
    print(f"Logging in: {username}")
    r1 = session.get(LOGIN_URL, timeout=60)
    r1.raise_for_status()
    soup = BeautifulSoup(r1.text, 'html.parser')
    token_input = soup.find('input', {'name': 'csrfmiddlewaretoken'})
    if not token_input or not token_input.get('value'):
        raise RuntimeError("CSRF token not found")
    csrf_token = token_input['value']
    login_payload = {
        "username": username,
        "password": password,
        "csrfmiddlewaretoken": csrf_token,
        "next": "/"
    }
    headers = {"Referer": LOGIN_URL}
    r2 = session.post(LOGIN_URL, data=login_payload, headers=headers, timeout=60)
    r2.raise_for_status()
    if "sessionid" not in session.cookies:
        if "Please enter a correct username and password" in r2.text:
            raise RuntimeError("Incorrect username or password")
        raise RuntimeError("Authentication failed")
    print("Login successful")
    return session

def get_django_admin_csrf_token(session, entity_type='property'):
    """Get CSRF token from Django admin page"""
    admin_add_page_url = f"{ADD_ENTITY_URL}?_changelist_filters=entity_type%3D{entity_type}"
    response = session.get(admin_add_page_url, timeout=60)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'html.parser')
    token_input = soup.find('input', {'name': 'csrfmiddlewaretoken'})
    if not token_input:
        raise RuntimeError("Could not parse Django admin CSRF token")
    return token_input['value']

def safe_dict_to_string(data):
    """
    Convert dict to string and replace apostrophes with asterisks.
    This handles special characters properly and matches Django's expected format.
    """
    try:
        json_str = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        parsed_data = json.loads(json_str)
        result_parts = ['{']
        items = []
        for key, value in parsed_data.items():
            if isinstance(value, str):
                clean_value = value.replace("'", "*")
                items.append(f"'{key}': '{clean_value}'")
            else:
                items.append(f"'{key}': {repr(value)}")
        result_parts.append(', '.join(items))
        result_parts.append('}')
        return ''.join(result_parts)
    except Exception as e:
        print(f"Error converting dict to string: {e}")
        try:
            result = repr(data)
            result = result.replace('"', "'").replace("'", "*", result.count("'") - 2)
            return result
        except:
            return str(data).replace("'", "*")

def parse_raw_value_string(raw_value_str):
    """
    Safely parse a raw value string that might contain special characters.
    Handles corrupted Django admin data with mixed quotes and special characters.
    """
    if not raw_value_str:
        return {}
    
    clean_str = html.unescape(raw_value_str).strip()
    
    try:
        parse_str = clean_str.replace("*", "'")
        result = ast.literal_eval(parse_str)
        return result
    except (ValueError, SyntaxError):
        pass
    
    try:
        if clean_str.startswith("'") and clean_str.endswith("'"):
            clean_str = clean_str[1:-1]
        elif clean_str.startswith('"') and clean_str.endswith('"'):
            clean_str = clean_str[1:-1]
        if clean_str.startswith('{') and clean_str.endswith('}'):
            clean_str = clean_str[1:-1]
        result = {}
        current_key = None
        current_value = ""
        in_quotes = False
        quote_char = None
        i = 0
        while i < len(clean_str):
            char = clean_str[i]
            if char in ["'", '"'] and (i == 0 or clean_str[i-1] != '\\'):
                if not in_quotes:
                    in_quotes = True
                    quote_char = char
                elif char == quote_char:
                    in_quotes = False
                    quote_char = None
            if char == ',' and not in_quotes:
                if current_key and current_value:
                    clean_value = current_value.strip()
                    if clean_value.startswith("'") and clean_value.endswith("'"):
                        clean_value = clean_value[1:-1]
                    elif clean_value.startswith('"') and clean_value.endswith('"'):
                        clean_value = clean_value[1:-1]
                    result[current_key] = clean_value
                current_key = None
                current_value = ""
            elif char == ':' and not in_quotes and current_key is None:
                key_part = current_value.strip()
                if key_part.startswith("'") and key_part.endswith("'"):
                    current_key = key_part[1:-1]
                elif key_part.startswith('"') and key_part.endswith('"'):
                    current_key = key_part[1:-1]
                else:
                    current_key = key_part
                current_value = ""
            else:
                current_value += char
            i += 1
        if current_key and current_value:
            clean_value = current_value.strip()
            if clean_value.startswith("'") and clean_value.endswith("'"):
                clean_value = clean_value[1:-1]
            elif clean_value.startswith('"') and clean_value.endswith('"'):
                clean_value = clean_value[1:-1]
            result[current_key] = clean_value
        if result:
            return result
    except Exception:
        pass
    
    return {}

def update_global_preferences(session, new_entity_name, entity_type):
    """
    Updates the global 'sdms_master_data_list' preference by adding a new entity.
    Supports both 'property' and 'bu' entity types.
    """
    preference_to_search = 'sdms_master_data_list'
    try:
        search_url = f"{BASE_URL}/admin/dynamic_preferences/globalpreferencemodel/?q={quote(preference_to_search)}"
        response = session.get(search_url, timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        link = (soup.select_one('#result_list th.field-verbose_name a') or 
                soup.select_one('#result_list .field-verbose_name a') or
                soup.select_one('#result_list a[href*="change"]'))
        if not link or not link.get('href'):
            return None
        change_page_url = f"{BASE_URL}{link['href']}"
        response = session.get(change_page_url, timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        raw_value_element = (soup.find("input", {"id": "id_raw_value"}) or 
                             soup.find("textarea", {"id": "id_raw_value"}) or
                             soup.find("input", {"name": "raw_value"}) or
                             soup.find("textarea", {"name": "raw_value"}))
        if not raw_value_element:
            return None
        if raw_value_element.name == "input":
            current_raw_value_str = raw_value_element.get("value", "")
        else:
            current_raw_value_str = raw_value_element.get_text() if hasattr(raw_value_element, 'get_text') else raw_value_element.text or ""
        if not current_raw_value_str.strip():
            return None
        data = parse_raw_value_string(current_raw_value_str)
        if not data:
            return None
        if entity_type == 'property':
            field_name = 'properties'
        elif entity_type == 'bu':
            field_name = 'bu'
        else:
            return None
        if field_name not in data:
            data[field_name] = ""
        current_list = [item.strip() for item in data.get(field_name, '').split(',') if item.strip()]
        if new_entity_name not in current_list:
            current_list.append(new_entity_name)
            current_list.sort()
            data[field_name] = ','.join(current_list)
        else:
            return data
        updated_raw_value_str = safe_dict_to_string(data)
        form = soup.find('form', id='globalpreferencemodel_form') or soup.find('form', {'method': 'post'})
        if not form:
            return None
        update_payload = {}
        csrf_input = (form.find('input', {'name': 'csrfmiddlewaretoken'}) or 
                      soup.find('input', {'name': 'csrfmiddlewaretoken'}))
        if not csrf_input:
            return None
        csrf_token = csrf_input.get('value', '')
        update_payload['csrfmiddlewaretoken'] = csrf_token
        for field in form.find_all(['input', 'textarea', 'select']):
            name = field.get('name')
            if not name: 
                continue
            if field.name == 'select':
                selected_option = field.find('option', selected=True)
                if selected_option:
                    update_payload[name] = selected_option.get('value', '')
                else:
                    first_option = field.find('option')
                    update_payload[name] = first_option.get('value', '') if first_option else ''
            elif field.name == 'textarea':
                update_payload[name] = field.get_text() if hasattr(field, 'get_text') else field.text or ''
            elif field.get('type') in ('checkbox', 'radio'):
                if field.has_attr('checked'):
                    update_payload[name] = field.get('value', 'on')
            elif field.get('type') not in ('submit', 'button', 'reset'):
                update_payload[name] = field.get('value', '')
        update_payload['raw_value'] = updated_raw_value_str
        update_payload['_save'] = 'Save'
        headers = {
            'Referer': change_page_url,
            'Content-Type': 'application/x-www-form-urlencoded; charset=utf-8',
            'Origin': BASE_URL,
            'X-CSRFToken': csrf_token,
        }
        try:
            update_resp = session.post(change_page_url, data=update_payload, headers=headers, timeout=20, allow_redirects=False)
            if update_resp.status_code in [200, 302]:
                return data
        except:
            pass
        return None
    except Exception as e:
        print(f"Error in update_global_preferences: {e}")
        return None

def delete_entity_by_name(session, entity_name, entity_type):
    """
    Helper function to delete an entity by name and type if global preferences update fails.
    This provides rollback capability.
    """
    try:
        if entity_type == 'property':
            list_url = PROPERTY_API_URL
        elif entity_type == 'bu':
            list_url = BU_API_URL
        else:
            return False
        response = session.get(list_url, timeout=60)
        response.raise_for_status()
        entities = response.json().get("results", [])
        target_entity = None
        for entity in entities:
            if entity.get('name') == entity_name:
                target_entity = entity
                break
        if not target_entity:
            return False
        entity_id = target_entity.get('id')
        delete_url = f"{BASE_URL}/admin/sdms/genericmeta/{entity_id}/delete/"
        delete_page_response = session.get(delete_url, timeout=60)
        delete_page_response.raise_for_status()
        soup = BeautifulSoup(delete_page_response.text, 'html.parser')
        form = soup.find('form', {'method': 'post'})
        if not form:
            return False
        csrf_input = form.find('input', {'name': 'csrfmiddlewaretoken'})
        if not csrf_input:
            return False
        csrf_token = csrf_input.get('value')
        delete_data = {'csrfmiddlewaretoken': csrf_token, 'post': 'yes'}
        headers = {'Content-Type': 'application/x-www-form-urlencoded', 'Referer': delete_url, 'Origin': BASE_URL}
        delete_response = session.post(delete_url, data=delete_data, headers=headers, timeout=15)
        return delete_response.status_code in [200, 302]
    except Exception as e:
        print(f"Error during deletion: {e}")
        return False

# --- API ENDPOINTS ---

@app.route('/api/get-bearer-token', methods=['POST'])
def get_bearer_token_endpoint():
    """Get OAuth Bearer token"""
    req_data = request.get_json()
    username = req_data.get('username')
    password = req_data.get('password')
    if not username or not password:
        return jsonify({"error": "Username and password required"}), 400
    try:
        token = get_bearer_token(username, password)
        return jsonify({"success": True, "bearer_token": token, "message": "Token obtained successfully"})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 401

@app.route('/api/get-data', methods=['POST'])
def get_data_proxy():
    """Fetch all entity data"""
    credentials = request.get_json()
    username, password = credentials.get('username'), credentials.get('password')
    if not all([username, password]):
        return jsonify({"error": "Username and password required"}), 400
    try:
        session = create_authenticated_session(username, password)
        responses = {
            "properties": session.get(PROPERTY_API_URL, timeout=60),
            "events": session.get(EVENT_API_URL, timeout=60),
            "bus": session.get(BU_API_URL, timeout=60),
            "pages": session.get(PAGE_API_URL, timeout=60),
        }
        for resp in responses.values(): 
            resp.raise_for_status()
        data = {key: resp.json().get("results", []) for key, resp in responses.items()}
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": f"Error: {e}"}), 500


# @app.route('/api/get-data', methods=['POST'])
# def get_data_proxy():
#     """Fetch all entity data"""
#     credentials = request.get_json()
#     username, password = credentials.get('username'), credentials.get('password')
#     if not all([username, password]):
#         return jsonify({"error": "Username and password required"}), 400
#     try:
#         session = create_authenticated_session(username, password)
        
#         # Make requests with better error handling
#         data = {}
#         api_configs = {
#             "properties": PROPERTY_API_URL,
#             "events": EVENT_API_URL,
#             "bus": BU_API_URL,
#             "pages": PAGE_API_URL,
#         }
        
#         for key, url in api_configs.items():
#             try:
#                 print(f"[API] Fetching {key} from {url}...")
#                 resp = session.get(url, timeout=60)
#                 resp.raise_for_status()
#                 data[key] = resp.json().get("results", [])
#                 print(f"[API] ✓ {key} fetched successfully")
#             except requests.exceptions.Timeout:
#                 print(f"[API] ✗ Timeout fetching {key} from {url}")
#                 return jsonify({"error": f"Timeout fetching {key} data"}), 504
#             except Exception as e:
#                 print(f"[API] ✗ Error fetching {key}: {e}")
#                 return jsonify({"error": f"Error fetching {key}: {str(e)}"}), 500
        
#         return jsonify(data)
#     except Exception as e:
#         print(f"[API] General error: {e}")
#         return jsonify({"error": f"Error: {e}"}), 500
    
# @app.route('/api/add-entity', methods=['POST'])
# def add_entity():
#     """Add a new entity (property, page, or bu)"""
#     try:
#         req_data = request.get_json()
#         if not req_data:
#             return jsonify({"success": False, "error": "Invalid JSON payload"}), 400

#         username = req_data.get('username')
#         password = req_data.get('password')
#         entity_data = req_data.get('property_data', {})
        
#         if not all([username, password, entity_data]):
#             return jsonify({"success": False, "error": "Missing required data: username, password, and property_data are required"}), 400

#         name = entity_data.get('name')
#         entity_type = entity_data.get('entity_type')

#         if not all([name, entity_type]):
#             return jsonify({"success": False, "error": "Entity name and type are required within property_data"}), 400
        
#         if entity_type not in ['property', 'page', 'bu']:
#             return jsonify({"success": False, "error": f"Invalid entity type: '{entity_type}'"}), 400

#         # --- Main Logic ---
#         session = create_authenticated_session(username, password)
#         csrf_token = get_django_admin_csrf_token(session, entity_type)
        
#         form_data = {
#             'csrfmiddlewaretoken': csrf_token,
#             'name': name,
#             'display_name': name,
#             'entity_type': entity_type,
#             'meta_data': json.dumps(entity_data.get('meta_data', {})),
#             'is_active': 'on',
#             '_save': 'Save'
#         }
        
#         form_data['is_active'] = 'on'

#         headers = {
#             'Content-Type': 'application/x-www-form-urlencoded',
#             'Referer': f"{ADD_ENTITY_URL}?_changelist_filters=entity_type%3D{entity_type}",
#             'Origin': BASE_URL
#         }
        
#         response = session.post(ADD_ENTITY_URL, data=form_data, headers=headers, allow_redirects=False, timeout=15)

#         if response.status_code != 302:
#             error_message = f"Failed to create entity '{name}'."
#             if 'errorlist' in response.text or 'already exists' in response.text:
#                 error_message += " The name may already exist."
#             return jsonify({"success": False, "error": error_message}), 500

#         message = f"{entity_type.capitalize()} '{name}' created successfully"
        
#         if entity_type in ['property', 'bu']:
#             updated_prefs = update_global_preferences(session, name, entity_type)
#             if updated_prefs:
#                 message += " and global preferences updated"
#                 return jsonify({"success": True, "message": message, "property_data": entity_data, "updated_global_preferences": updated_prefs})
#             else:
#                 # CRITICAL: Preference update failed, attempt rollback
#                 rollback_success = delete_entity_by_name(session, name, entity_type)
#                 if rollback_success:
#                     return jsonify({"success": False, "error": "Failed to update global preferences. The entity creation has been rolled back."}), 500
#                 else:
#                     return jsonify({"success": False, "error": "CRITICAL: Entity was created, but preference update and rollback both failed. Manual intervention required."}), 500

#         # This path is for entity types that don't require preference updates (e.g., 'page')
#         return jsonify({"success": True, "message": message, "property_data": entity_data})

#     except Exception as e:
#         traceback.print_exc()
#         return jsonify({"success": False, "error": f"Error: {e}"}), 500


@app.route('/api/add-entity', methods=['POST'])
def add_entity():
    """Add a new entity (property, page, or bu)"""
    try:
        req_data = request.get_json()
        if not req_data:
            return jsonify({"success": False, "error": "Invalid JSON payload"}), 400

        username = req_data.get('username')
        password = req_data.get('password')
        entity_data = req_data.get('property_data', {})
        
        if not all([username, password, entity_data]):
            return jsonify({"success": False, "error": "Missing required data: username, password, and property_data are required"}), 400

        name = entity_data.get('name')
        entity_type = entity_data.get('entity_type')

        if not all([name, entity_type]):
            return jsonify({"success": False, "error": "Entity name and type are required within property_data"}), 400
        
        if entity_type not in ['property', 'page', 'bu']:
            return jsonify({"success": False, "error": f"Invalid entity type: '{entity_type}'"}), 400

        # --- Main Logic ---
        session = create_authenticated_session(username, password)
        
        # Get the add page to inspect the is_active field options
        admin_add_page_url = f"{ADD_ENTITY_URL}?_changelist_filters=entity_type%3D{entity_type}"
        response = session.get(admin_add_page_url, timeout=60)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Find the is_active field to determine correct value
        is_active_value = 'True'  # Default value
        is_active_field = soup.find('select', {'name': 'is_active'}) or soup.find('select', {'id': 'id_is_active'})
        
        if is_active_field:
            # Find the option that represents "True" or "Yes"
            options = is_active_field.find_all('option')
            for option in options:
                option_text = option.get_text().strip().lower()
                if option_text in ['yes', 'true', '1']:
                    is_active_value = option.get('value', 'True')
                    print(f"Found is_active value from form: {is_active_value}")
                    break
        
        # Get CSRF token
        token_input = soup.find('input', {'name': 'csrfmiddlewaretoken'})
        if not token_input or not token_input.get('value'):
            raise RuntimeError("CSRF token not found")
        csrf_token = token_input['value']
        
        # Prepare form data with is_active ALWAYS set to True
        form_data = {
            'csrfmiddlewaretoken': csrf_token,
            'name': name,
            'display_name': name,
            'entity_type': entity_type,
            'meta_data': json.dumps(entity_data.get('meta_data', {})),
            'is_active': is_active_value,  # ✓ ALWAYS ACTIVE - Dynamically determined from form
            '_save': 'Save'
        }
        
        # Log to confirm is_active is set
        print(f"Creating entity '{name}' (type: {entity_type}) with is_active: {form_data['is_active']}")
        
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Referer': admin_add_page_url,
            'Origin': BASE_URL
        }
        
        response = session.post(ADD_ENTITY_URL, data=form_data, headers=headers, allow_redirects=False, timeout=15)

        if response.status_code != 302:
            error_message = f"Failed to create entity '{name}'."
            if 'errorlist' in response.text or 'already exists' in response.text:
                error_message += " The name may already exist."
            return jsonify({"success": False, "error": error_message}), 500

        message = f"{entity_type.capitalize()} '{name}' created successfully with is_active=True"
        
        if entity_type in ['property', 'bu']:
            updated_prefs = update_global_preferences(session, name, entity_type)
            if updated_prefs:
                message += " and global preferences updated"
                return jsonify({"success": True, "message": message, "property_data": entity_data, "updated_global_preferences": updated_prefs})
            else:
                # CRITICAL: Preference update failed, attempt rollback
                rollback_success = delete_entity_by_name(session, name, entity_type)
                if rollback_success:
                    return jsonify({"success": False, "error": "Failed to update global preferences. The entity creation has been rolled back."}), 500
                else:
                    return jsonify({"success": False, "error": "CRITICAL: Entity was created, but preference update and rollback both failed. Manual intervention required."}), 500

        # This path is for entity types that don't require preference updates (e.g., 'page')
        return jsonify({"success": True, "message": message, "property_data": entity_data})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"Error: {e}"}), 500
    
@app.route('/api/get-raw-value', methods=['GET'])
def get_raw_value():
    """Get raw preference value"""
    preference_name = request.args.get('preference', 'sdms_master_data_list')
    username = request.args.get('username')
    password = request.args.get('password')
    if not username or not password:
        return jsonify({"error": "Username and password required"}), 400
    try:
        session = create_authenticated_session(username, password)
        search_url = f"{BASE_URL}/admin/dynamic_preferences/globalpreferencemodel/?q={quote(preference_name)}"
        resp = session.get(search_url, timeout=60)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'html.parser')
        link = soup.select_one('#result_list th.field-verbose_name a')
        if not link or not link.get('href'):
            return jsonify({"error": f"Preference '{preference_name}' not found"}), 404
        change_page_url = f"{BASE_URL}{link['href']}"
        resp = session.get(change_page_url, timeout=60)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'html.parser')
        td = soup.find('td', {'class': 'field-raw_value'})
        raw_value_str = html.unescape(td.get_text().strip()) if td else ""
        raw_value_dict = parse_raw_value_string(raw_value_str)
        return jsonify({"preference": preference_name, "raw_value": raw_value_dict})
    except Exception as e:
        return jsonify({"error": f"Error: {e}"}), 500

@app.route('/api/submit-data', methods=['POST'])
def submit_data():
    """Submit data ingestion - supports both bearer token and username/password"""
    req_data = request.get_json()
    bearer_token = req_data.get('bearer_token')
    username = req_data.get('username')
    password = req_data.get('password')
    processed_data = req_data.get('data', [])
    
    if not bearer_token:
        if username and password:
            try:
                print(f"No bearer token provided, generating one for user: {username}")
                bearer_token = get_bearer_token(username, password)
            except Exception as e:
                return jsonify({"success": False, "error": f"Failed to authenticate: {str(e)}"}), 401
        else:
            return jsonify({"success": False, "error": "Either bearer_token or username+password required"}), 400
    
    if not processed_data:
        return jsonify({"success": False, "error": "No data provided"}), 400
    
    start_date = req_data.get('start_date')
    end_date = req_data.get('end_date')
    
    if not start_date or not end_date:
        dates = [row.get('date') for row in processed_data if row.get('date')]
        if dates:
            start_date = min(dates)
            end_date = max(dates)
            print(f"Auto-detected date range: {start_date} to {end_date}")
        else:
            start_date = datetime.now().strftime('%Y-%m-%d')
            end_date = datetime.now().strftime('%Y-%m-%d')
            print(f"No dates in data, using today: {start_date}")
    try:
        csv_buffer = io.StringIO()
        fieldnames = ['date', 'event', 'property', 'page', 'bu', 'supply', 'allocation', 'impressions', 'rate', 'price_type']
        writer = csv.DictWriter(csv_buffer, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(processed_data)
        csv_content = csv_buffer.getvalue()
        csv_buffer.close()
        csv_content_with_bom = '\ufeff' + csv_content
        csv_bytes = csv_content_with_bom.encode('utf-8')
        file_name = f"ingestion_{datetime.now().strftime('%Y%m%d%H%M%S')}.csv"
        post_save_args = {
            "sdms.utils.create_or_update_calculated_imps": {"end_date": end_date, "start_date": start_date},
            "sdms.utils.create_or_update_revenue_in_sdms": {"end_date": end_date, "start_date": start_date}
        }
        files = {
            'data_file': (file_name, csv_bytes, 'application/octet-stream'),
            'file_name': (None, file_name),
            'ingestion_type': (None, 'function_based'),
            'function_name': (None, 'sdms_data_ingestion'),
            'content_type': (None, '1152'),
            'post_save_func_args': (None, json.dumps(post_save_args, separators=(',', ':')))
        }
        headers = {
            'Authorization': f'Bearer {bearer_token}',
            'Referer': f'{BASE_URL}/phoenix/tools/supplyCenter',
            'Accept': 'application/json, text/plain, */*',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'sec-ch-ua': '"Chromium";v="140", "Not=A?Brand";v="24", "Google Chrome";v="140"',
            'sec-ch-ua-mobile': '?0',
            'sec-ch-ua-platform': '"Windows"'
        }
        print(f"Submitting to: {INGESTION_URL}")
        print(f"File: {file_name}, Rows: {len(processed_data)}, Range: {start_date} to {end_date}")
        response = requests.post(INGESTION_URL, files=files, headers=headers, timeout=60)
        print(f"Response: {response.status_code}")
        try:
            response_json = response.json()
        except:
            response_json = {"raw_response": response.text[:500]}
        if response.status_code == 200:
            return jsonify({"success": True, "message": "Data submitted successfully", "response": response_json, "status_code": response.status_code, "rows_submitted": len(processed_data)})
        else:
            return jsonify({"success": False, "error": f"Submission failed with HTTP {response.status_code}", "response": response_json, "status_code": response.status_code}), response.status_code
    except requests.exceptions.RequestException as e:
        error_msg = f"Request failed: {str(e)}"
        if hasattr(e, 'response') and e.response is not None:
            try:
                error_details = e.response.json()
                error_msg += f" - Details: {error_details}"
            except:
                error_msg += f" - Status: {e.response.status_code}"
        print(f"ERROR: {error_msg}")
        return jsonify({"success": False, "error": error_msg}), 500
    except Exception as e:
        error_msg = f"Unexpected error: {str(e)}"
        print(f"ERROR: {error_msg}")
        traceback.print_exc()
        return jsonify({"success": False, "error": error_msg}), 500

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    try:
        return jsonify({"status": "healthy", "service": "Data Ingestion Tool API", "timestamp": datetime.now().isoformat(), "version": "1.0.0", "environment": BASE_URL}), 200
    except Exception as e:
        return jsonify({"status": "unhealthy", "error": str(e), "timestamp": datetime.now().isoformat()}), 500

@app.route('/')
def index():
    """Main interface"""
    return render_template('index.html')

# if __name__ == "__main__":
#     print("\n" + "="*60)
#     print("  Data Conversion Tool API Server")
#     print("="*60)
#     print("\nEndpoints:")
#     print("  POST /api/get-bearer-token  - Get OAuth Bearer token")
#     print("  POST /api/get-data          - Fetch data")
#     print("  POST /api/add-entity        - Add entity")
#     print("  GET  /api/get-raw-value     - Get preference")
#     print("  POST /api/submit-data       - Submit data")
#     print("  GET  /health                - Health check")
#     print("  GET  /                      - Main interface")
#     print("\n" + "="*60)
#     debug_mode = os.getenv('FLASK_ENV') == 'production'
#     port = int(os.getenv('DAILY_APP_PORT', 7744))
#     host = os.getenv('Daily_APP_HOST', '0.0.0.0')
#     print(f"\nStarting on {host}:{port}")
#     print(f"Debug: {debug_mode}, Base URL: {BASE_URL}\n" + "="*60 + "\n")
#     app.run(debug=debug_mode, host=host, port=port)

# if __name__ == "__main__":
#     print("\n" + "="*60)
#     print("  Data Conversion Tool API Server")
#     print("="*60)
#     print("\nEndpoints:")
#     print("  POST /api/get-bearer-token  - Get OAuth Bearer token")
#     print("  POST /api/get-data          - Fetch data")
#     print("  POST /api/add-entity        - Add entity")
#     print("  GET  /api/get-raw-value     - Get preference")
#     print("  POST /api/submit-data       - Submit data")
#     print("  GET  /health                - Health check")
#     print("  GET  /                      - Main interface")
#     print("\n" + "="*60)
    
#     # Fix the debug mode logic
#     debug_mode = os.getenv('FLASK_ENV', 'production') == 'development'
    
#     # Fix the typo
#     port = int(os.getenv('DAILY_APP_PORT', 7744))
#     host = os.getenv('DAILY_APP_HOST', '0.0.0.0')  # Fixed: was 'Daily_APP_HOST'
    
#     print(f"\nStarting on {host}:{port}")
#     print(f"Debug: {debug_mode}, Base URL: {BASE_URL}\n" + "="*60 + "\n")
    
#     app.run(debug=debug_mode, host=host, port=port)


if __name__ == "__main__":
    # Fix the debug mode logic
    # This correctly sets debug_mode to True only when FLASK_ENV is 'development'
    debug_mode = os.getenv('FLASK_ENV', 'production') == 'development'
    
    # Fix the typo
    port = int(os.getenv('DAILY_APP_PORT', 7744))
    # Corrected: 'Daily_APP_HOST' -> 'DAILY_APP_HOST'
    host = os.getenv('DAILY_APP_HOST', '0.0.0.0')
    
    print(f"\nStarting on {host}:{port}")
    print(f"Debug: {debug_mode}, Base URL: {BASE_URL}\n" + "="*60 + "\n")
    
    app.run(debug=debug_mode, host=host, port=port)
