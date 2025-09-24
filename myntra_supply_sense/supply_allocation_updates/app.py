import requests
import json
import ast
import html
from flask import Flask, jsonify, request, render_template
from flask_cors import CORS
from bs4 import BeautifulSoup
from urllib.parse import quote
import traceback
from datetime import datetime
import io
import csv

# --- 1. CONFIGURATION ---
BASE_URL = "https://myntra-uat.voiro.com"
LOGIN_URL = f"{BASE_URL}/report_builder/api/api-auth/login/"
PROPERTY_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=property&start=0&length=1000"
EVENT_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=event&start=0&length=1000"
BU_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=bu&start=0&length=1000"
PAGE_API_URL = f"{BASE_URL}/sdms/genericMeta/?fields=id,name&entity_type=page&start=0&length=1000"
ADD_ENTITY_URL = f"{BASE_URL}/admin/sdms/genericmeta/add/"
INGESTION_URL = f"{BASE_URL}/core/genericDataIngestion/?data_file"

# --- 2. FLASK APP SETUP ---
app = Flask(__name__)
CORS(app)

# --- 3. HELPER FUNCTIONS ---
def create_authenticated_session(username, password):
    session = requests.Session()
    r1 = session.get(LOGIN_URL, timeout=10)
    r1.raise_for_status()
    csrf_token = session.cookies.get("csrftoken")
    if not csrf_token:
        raise RuntimeError("CSRF token not found on login page.")
    login_payload = {
        "username": username,
        "password": password,
        "csrfmiddlewaretoken": csrf_token,
        "next": "/"
    }
    headers = {"Referer": LOGIN_URL}
    r2 = session.post(LOGIN_URL, data=login_payload, headers=headers, timeout=10)
    r2.raise_for_status()
    if "sessionid" not in session.cookies:
        raise RuntimeError("Authentication failed. Please check credentials.")
    return session

def get_django_admin_csrf_token(session, entity_type='property'):
    admin_add_page_url = f"{ADD_ENTITY_URL}?_changelist_filters=entity_type%3D{entity_type}"
    response = session.get(admin_add_page_url, timeout=10)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'html.parser')
    token_input = soup.find('input', {'name': 'csrfmiddlewaretoken'})
    if not token_input:
        raise RuntimeError("Could not parse Django admin CSRF token.")
    return token_input['value']

def safe_dict_to_string(data):
    """
    FIXED: Convert dict to string and replace apostrophes with asterisks.
    This handles special characters properly and matches Django's expected format.
    """
    try:
        # Convert to JSON first to normalize the structure
        json_str = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
        
        # Parse it back to ensure it's properly formatted
        parsed_data = json.loads(json_str)
        
        # Build dict string format that Django admin expects
        result_parts = []
        result_parts.append('{')
        
        items = []
        for key, value in parsed_data.items():
            # Use single quotes for keys and values to match Django's preference format
            if isinstance(value, str):
                # FIXED: Replace apostrophes with asterisks instead of escaping
                clean_value = value.replace("'", "*")
                items.append(f"'{key}': '{clean_value}'")
            else:
                items.append(f"'{key}': {repr(value)}")
        
        result_parts.append(', '.join(items))
        result_parts.append('}')
        
        return ''.join(result_parts)
        
    except Exception as e:
        print(f"❌ Error converting dict to string: {e}")
        # Ultimate fallback - use repr but replace apostrophes
        try:
            result = repr(data)
            result = result.replace('"', "'").replace("'", "*", result.count("'") - 2)  # Keep outer quotes
            return result
        except:
            return str(data).replace("'", "*")

def parse_raw_value_string(raw_value_str):
    """
    FIXED: Safely parse a raw value string that might contain special characters.
    Handles corrupted Django admin data with mixed quotes and special characters.
    """
    if not raw_value_str:
        return {}
    
    # First, unescape any HTML entities that might be present
    import html
    clean_str = html.unescape(raw_value_str).strip()
    
    print(f"🔧 Attempting to parse: {repr(clean_str[:200])}...")
    
    # Method 1: Try ast.literal_eval with asterisk conversion
    try:
        parse_str = clean_str.replace("*", "'")
        result = ast.literal_eval(parse_str)
        print("✅ Successfully parsed with ast.literal_eval (Method 1)")
        return result
    except (ValueError, SyntaxError) as e:
        print(f"⚠️ Method 1 failed: {e}")
    
    # Method 2: Manual string cleaning for corrupted Django data
    try:
        print("🔧 Trying Method 2: Manual string cleaning...")
        
        # Clean up the string by fixing common issues
        clean_str = clean_str.strip()
        
        # Remove outer quotes if they exist and are mismatched
        if clean_str.startswith("'") and clean_str.endswith("'"):
            clean_str = clean_str[1:-1]
        elif clean_str.startswith('"') and clean_str.endswith('"'):
            clean_str = clean_str[1:-1]
        
        # Now we expect the format: {key: value, key: value}
        # Remove outer braces
        if clean_str.startswith('{') and clean_str.endswith('}'):
            clean_str = clean_str[1:-1]
        
        # Parse manually by splitting on commas outside quotes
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
                # Process the current key-value pair
                if current_key and current_value:
                    # Clean the value
                    clean_value = current_value.strip()
                    if clean_value.startswith("'") and clean_value.endswith("'"):
                        clean_value = clean_value[1:-1]
                    elif clean_value.startswith('"') and clean_value.endswith('"'):
                        clean_value = clean_value[1:-1]
                    result[current_key] = clean_value
                
                # Reset for next pair
                current_key = None
                current_value = ""
            elif char == ':' and not in_quotes and current_key is None:
                # This is the separator between key and value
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
        
        # Process the last key-value pair
        if current_key and current_value:
            clean_value = current_value.strip()
            if clean_value.startswith("'") and clean_value.endswith("'"):
                clean_value = clean_value[1:-1]
            elif clean_value.startswith('"') and clean_value.endswith('"'):
                clean_value = clean_value[1:-1]
            result[current_key] = clean_value
        
        if result:
            print(f"✅ Successfully parsed with manual method (Method 2): {list(result.keys())}")
            return result
            
    except Exception as e2:
        print(f"⚠️ Method 2 failed: {e2}")
    
    # Method 3: Regex-based parsing as last resort
    try:
        print("🔧 Trying Method 3: Regex-based parsing...")
        import re
        
        # Find all key-value pairs using regex
        # This pattern looks for 'key': 'value' or "key": "value"
        pattern = r'''['"]([^'"]+)['"]\s*:\s*['"]([^'"]*(?:[^'"]|\\['"'])*?)['"]'''
        matches = re.findall(pattern, clean_str)
        
        result = {}
        for key, value in matches:
            # Replace asterisks back to apostrophes in values
            clean_value = value.replace('*', "'")
            result[key] = clean_value
        
        if result:
            print(f"✅ Successfully parsed with regex method (Method 3): {list(result.keys())}")
            return result
            
    except Exception as e3:
        print(f"⚠️ Method 3 failed: {e3}")
    
    # Method 4: Fallback - try to extract just the parts we need
    try:
        print("🔧 Trying Method 4: Extract key sections...")
        
        # Look for patterns like 'properties': '...' and 'bu': '...'
        import re
        result = {}
        
        # Extract properties
        props_match = re.search(r"'properties'\s*:\s*'([^']*(?:\\'[^']*)*)'", clean_str)
        if not props_match:
            props_match = re.search(r'"properties"\s*:\s*"([^"]*(?:\\"[^"]*)*)"', clean_str)
        if props_match:
            result['properties'] = props_match.group(1).replace('*', "'")
        
        # Extract bus
        bus_match = re.search(r"'bu'\s*:\s*'([^']*(?:\\'[^']*)*)'", clean_str)
        if not bus_match:
            bus_match = re.search(r'"bu"\s*:\s*"([^"]*(?:\\"[^"]*)*)"', clean_str)
        if bus_match:
            result['bu'] = bus_match.group(1).replace('*', "'")
        
        if result:
            print(f"✅ Successfully extracted key sections (Method 4): {list(result.keys())}")
            return result
            
    except Exception as e4:
        print(f"⚠️ Method 4 failed: {e4}")
    
    print(f"❌ All parsing methods failed for: {repr(raw_value_str[:100])}...")
    return {}

# --- UPDATED FUNCTION TO HANDLE BOTH PROPERTIES AND BUs ---
def update_global_preferences(session, new_entity_name, entity_type):
    """
    FIXED: Updates the global 'sdms_master_data_list' preference by adding a new entity.
    Now supports both 'property' and 'bu' entity types.
    Fixed to handle special characters and ensure history tracking.
    """
    preference_to_search = 'sdms_master_data_list'
    try:
        # Step 1: Search for the preference to get its specific change URL.
        search_url = f"{BASE_URL}/admin/dynamic_preferences/globalpreferencemodel/?q={quote(preference_to_search)}"
        print(f"🔍 Searching for preference at: {search_url}")
        response = session.get(search_url, timeout=15)
        response.raise_for_status()
        
        # Debug: Check if we got a valid response
        if "django.contrib.admin" not in response.text.lower() and "preferences" not in response.text.lower():
            print("❌ Response doesn't look like Django admin page")
            print(f"Response preview: {response.text[:500]}")
            return None
            
        soup = BeautifulSoup(response.text, 'html.parser')

        # Find the link to the change page - try multiple selectors
        link = (soup.select_one('#result_list th.field-verbose_name a') or 
                soup.select_one('#result_list .field-verbose_name a') or
                soup.select_one('#result_list a[href*="change"]'))
        
        if not link or not link.get('href'):
            print("❌ Preference link not found on search page.")
            print("🔍 Available links in result_list:")
            result_links = soup.select('#result_list a')
            for i, result_link in enumerate(result_links[:5]):  # Show first 5 links
                print(f"   {i+1}. {result_link.get('href', 'NO_HREF')} - {result_link.get_text().strip()[:50]}")
            
            # Try alternative approach - look for the preference in the table
            rows = soup.select('#result_list tbody tr')
            for row in rows:
                name_cell = row.select_one('th.field-verbose_name') or row.select_one('.field-verbose_name')
                if name_cell and preference_to_search.lower() in name_cell.get_text().lower():
                    change_link = row.select_one('a')
                    if change_link:
                        link = change_link
                        break
            
            if not link:
                return None

        change_page_url = f"{BASE_URL}{link['href']}"
        print(f"🔗 Found change page URL: {change_page_url}")

        # Step 2: Fetch the change page to get current values and form structure.
        print("📄 Fetching change page...")
        response = session.get(change_page_url, timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')

        # Debug: Check if this is the right page
        if "globalpreferencemodel" not in response.text.lower():
            print("❌ Change page doesn't look correct")
            print(f"URL: {change_page_url}")
            print(f"Response preview: {response.text[:500]}")
            return None

        # Step 3: Extract and modify the raw_value - try multiple approaches
        print("🔍 Looking for raw_value field...")
        raw_value_element = (soup.find("input", {"id": "id_raw_value"}) or 
                           soup.find("textarea", {"id": "id_raw_value"}) or
                           soup.find("input", {"name": "raw_value"}) or
                           soup.find("textarea", {"name": "raw_value"}))
        
        if not raw_value_element:
            print("❌ raw_value input/textarea not found on change page.")
            print("🔍 Available form fields:")
            form_fields = soup.find_all(['input', 'textarea'], {'name': True})
            for field in form_fields[:10]:  # Show first 10 fields
                print(f"   - {field.get('name')} (type: {field.name}, id: {field.get('id', 'NO_ID')})")
            return None
        
        # Get the current raw value and handle HTML escaping properly
        if raw_value_element.name == "input":
            current_raw_value_str = raw_value_element.get("value", "")
        else:
            current_raw_value_str = raw_value_element.get_text() if hasattr(raw_value_element, 'get_text') else raw_value_element.text or ""
        
        print(f"📄 Current raw_value from form: {repr(current_raw_value_str)}")
        
        if not current_raw_value_str.strip():
            print("❌ Raw value is empty")
            return None
        
        # Use the improved parsing function
        data = parse_raw_value_string(current_raw_value_str)
        if not data:
            print("❌ Failed to parse current preferences data.")
            print(f"Raw string was: {repr(current_raw_value_str)}")
            return None

        print(f"✅ Parsed preference data: {data}")

        # FIXED: Handle both properties and bu
        if entity_type == 'property':
            field_name = 'properties'
        elif entity_type == 'bu':
            field_name = 'bu'  # Corrected: field name is 'bu' not 'bus'
        else:
            print(f"❌ Unsupported entity type for global preferences: {entity_type}")
            return None

        # Check if the field exists in the preferences
        if field_name not in data:
            print(f"⚠️ Field '{field_name}' not found in preferences. Available fields: {list(data.keys())}")
            data[field_name] = ""  # Initialize if missing

        # Get current list and add new entity if not present
        current_list = [item.strip() for item in data.get(field_name, '').split(',') if item.strip()]
        print(f"📋 Current {field_name} list: {current_list}")

        if new_entity_name not in current_list:
            current_list.append(new_entity_name)
            print(f"➕ Added new {entity_type}: {new_entity_name}")
            current_list.sort()  # Sort alphabetically for consistency
            data[field_name] = ','.join(current_list)
            print(f"📋 Updated {field_name} list: {current_list}")
        else:
            print(f"✔ {entity_type.capitalize()} '{new_entity_name}' already exists.")
            return data

        # Use safe_dict_to_string() for proper special character handling
        updated_raw_value_str = safe_dict_to_string(data)
        print(f"📝 Updated raw_value string: {updated_raw_value_str}")

        # Step 4: Build form payload - more robust approach
        print("📤 Building full form payload for submission...")
        form = soup.find('form', id='globalpreferencemodel_form') or soup.find('form', {'method': 'post'})
        if not form:
            print("❌ Could not find any form on the page.")
            print("🔍 Available forms:")
            all_forms = soup.find_all('form')
            for i, f in enumerate(all_forms):
                print(f"   Form {i+1}: id='{f.get('id', 'NO_ID')}', method='{f.get('method', 'GET')}'")
            return None

        # Build payload by examining all form elements
        update_payload = {}
        
        # Get CSRF token first - this is crucial
        csrf_input = (form.find('input', {'name': 'csrfmiddlewaretoken'}) or 
                     soup.find('input', {'name': 'csrfmiddlewaretoken'}))
        if not csrf_input:
            print("❌ CSRF token not found in form!")
            return None
        
        csrf_token = csrf_input.get('value', '')
        update_payload['csrfmiddlewaretoken'] = csrf_token
        print(f"🔐 CSRF Token found: {csrf_token[:20]}...")

        # Process all form fields
        for field in form.find_all(['input', 'textarea', 'select']):
            name = field.get('name')
            if not name: 
                continue
                
            if field.name == 'select':
                selected_option = field.find('option', selected=True)
                if selected_option:
                    update_payload[name] = selected_option.get('value', '')
                else:
                    # If no option is selected, use the first option or empty
                    first_option = field.find('option')
                    update_payload[name] = first_option.get('value', '') if first_option else ''
            elif field.name == 'textarea':
                update_payload[name] = field.get_text() if hasattr(field, 'get_text') else field.text or ''
            elif field.get('type') in ('checkbox', 'radio'):
                if field.has_attr('checked'):
                    update_payload[name] = field.get('value', 'on')
            elif field.get('type') not in ('submit', 'button', 'reset'):
                update_payload[name] = field.get('value', '')

        # Override with our modified raw_value
        update_payload['raw_value'] = updated_raw_value_str
        
        # Add save action
        update_payload['_save'] = 'Save'

        print(f"🔧 Final payload keys: {list(update_payload.keys())}")
        print(f"🔧 Payload size: {len(str(update_payload))} characters")

        # Step 5: Submit with enhanced error handling
        headers = {
            'Referer': change_page_url,
            'Content-Type': 'application/x-www-form-urlencoded; charset=utf-8',
            'Origin': BASE_URL,
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,image/apng,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
            'Accept-Encoding': 'gzip, deflate, br',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1',
            'X-CSRFToken': csrf_token,
        }
        
        print("📤 Submitting updated preferences to the server...")
        
        try:
            update_resp = session.post(
                change_page_url, 
                data=update_payload, 
                headers=headers, 
                timeout=20,
                allow_redirects=False  # Don't follow redirects to see the actual response
            )
            
            print(f"📨 Server response status: {update_resp.status_code}")
            print(f"📨 Response headers: {dict(update_resp.headers)}")
            
            if update_resp.status_code == 302:
                print("✅ Global preferences updated successfully (redirect received).")
                print("✅ Change should now appear in history tab.")
                return data
            elif update_resp.status_code == 200:
                # Check if the response contains success indicators or error messages
                response_text = update_resp.text
                if "was changed successfully" in response_text.lower() or "successfully" in response_text.lower():
                    print("✅ Global preferences updated successfully (success message found).")
                    return data
                else:
                    print("⚠️ Got 200 but no clear success indicator")
                    print(f"Response preview: {response_text[:1000]}...")
                    # Still try to parse errors
                    error_soup = BeautifulSoup(response_text, 'html.parser')
                    error_messages = error_soup.find_all(['div', 'ul'], class_=['errorlist', 'errors'])
                    if error_messages:
                        print("🔍 Found error messages:")
                        for msg in error_messages:
                            print(f"   - {msg.get_text().strip()}")
                        return None
                    else:
                        print("🤔 No clear errors found, assuming success")
                        return data
            else:
                print(f"⚠️ Update failed. Server responded with status {update_resp.status_code}.")
                print(f"Response content preview: {update_resp.text[:1500]}...")
                return None
                
        except requests.exceptions.Timeout:
            print("❌ Request timeout - server took too long to respond")
            return None
        except requests.exceptions.RequestException as e:
            print(f"❌ Request failed: {e}")
            return None

    except Exception as e:
        print(f"❌ An unexpected error occurred in update_global_preferences: {e}")
        import traceback
        traceback.print_exc()
        return None

# --- 4. API ENDPOINTS ---
@app.route('/api/get-data', methods=['POST'])
def get_data_proxy():
    credentials = request.get_json()
    username, password = credentials.get('username'), credentials.get('password')
    if not all([username, password]):
        return jsonify({"error": "Username and password are required."}), 400
    try:
        session = create_authenticated_session(username, password)
        responses = {
            "properties": session.get(PROPERTY_API_URL, timeout=10),
            "events": session.get(EVENT_API_URL, timeout=10),
            "bus": session.get(BU_API_URL, timeout=10),
            "pages": session.get(PAGE_API_URL, timeout=10),
        }
        for resp in responses.values(): 
            resp.raise_for_status()
        data = {key: resp.json().get("results", []) for key, resp in responses.items()}
        return jsonify(data)
    except Exception as e:
        return jsonify({"error": f"An error occurred: {e}"}), 500

def delete_entity_by_name(session, entity_name, entity_type):
    """
    Helper function to delete an entity by name and type if global preferences update fails.
    This provides rollback capability.
    """
    try:
        print(f"🗑️ Attempting to delete {entity_type} '{entity_name}' due to global preferences failure...")
        
        # First, find the entity in the list
        if entity_type == 'property':
            list_url = PROPERTY_API_URL
        elif entity_type == 'bu':
            list_url = BU_API_URL
        else:
            print(f"❌ Cannot delete entity of type: {entity_type}")
            return False
        
        # Get the entity list to find the ID
        response = session.get(list_url, timeout=10)
        response.raise_for_status()
        entities = response.json().get("results", [])
        
        target_entity = None
        for entity in entities:
            if entity.get('name') == entity_name:
                target_entity = entity
                break
        
        if not target_entity:
            print(f"❌ Could not find {entity_type} '{entity_name}' to delete")
            return False
        
        entity_id = target_entity.get('id')
        delete_url = f"{BASE_URL}/admin/sdms/genericmeta/{entity_id}/delete/"
        
        # Get the delete confirmation page
        delete_page_response = session.get(delete_url, timeout=10)
        delete_page_response.raise_for_status()
        soup = BeautifulSoup(delete_page_response.text, 'html.parser')
        
        # Find the delete form and CSRF token
        form = soup.find('form', {'method': 'post'})
        if not form:
            print("❌ Could not find delete form")
            return False
        
        csrf_input = form.find('input', {'name': 'csrfmiddlewaretoken'})
        if not csrf_input:
            print("❌ Could not find CSRF token in delete form")
            return False
        
        csrf_token = csrf_input.get('value')
        
        # Submit the delete form
        delete_data = {
            'csrfmiddlewaretoken': csrf_token,
            'post': 'yes'  # Django admin delete confirmation
        }
        
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Referer': delete_url,
            'Origin': BASE_URL
        }
        
        delete_response = session.post(delete_url, data=delete_data, headers=headers, timeout=15)
        
        if delete_response.status_code in [200, 302]:
            print(f"✅ Successfully deleted {entity_type} '{entity_name}'")
            return True
        else:
            print(f"❌ Failed to delete {entity_type} '{entity_name}'. Status: {delete_response.status_code}")
            return False
            
    except Exception as e:
        print(f"❌ Error during entity deletion: {e}")
        return False

@app.route('/api/add-entity', methods=['POST'])
def add_entity():
    req_data = request.get_json()
    username, password = req_data.get('username'), req_data.get('password')
    entity_data = req_data.get('property_data', {})
    if not all([username, password, entity_data]):
        return jsonify({"error": "Missing required data."}), 400

    name, entity_type = entity_data.get('name'), entity_data.get('entity_type')
    if not all([name, entity_type]):
        return jsonify({"error": "Entity name and type are required."}), 400
    if entity_type not in ['property', 'page', 'bu']:
        return jsonify({"error": "Invalid entity type."}), 400

    try:
        session = create_authenticated_session(username, password)
        
        # For property and bu types, check global preferences first
        if entity_type in ['property', 'bu']:
            print(f"🔍 Pre-checking global preferences update capability for {entity_type}...")
            
            # Try to access and parse global preferences before creating entity
            try:
                preference_to_search = 'sdms_master_data_list'
                search_url = f"{BASE_URL}/admin/dynamic_preferences/globalpreferencemodel/?q={quote(preference_to_search)}"
                response = session.get(search_url, timeout=15)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, 'html.parser')
                link = (soup.select_one('#result_list th.field-verbose_name a') or 
                       soup.select_one('#result_list .field-verbose_name a') or
                       soup.select_one('#result_list a[href*="change"]'))
                
                if not link:
                    return jsonify({
                        "success": False, 
                        "error": f"Cannot access global preferences. {entity_type.capitalize()} creation aborted to maintain data consistency."
                    }), 500
                
                change_page_url = f"{BASE_URL}{link['href']}"
                response = session.get(change_page_url, timeout=15)
                response.raise_for_status()
                soup = BeautifulSoup(response.text, 'html.parser')
                
                raw_value_element = (soup.find("input", {"id": "id_raw_value"}) or 
                                   soup.find("textarea", {"id": "id_raw_value"}) or
                                   soup.find("input", {"name": "raw_value"}) or
                                   soup.find("textarea", {"name": "raw_value"}))
                
                if not raw_value_element:
                    return jsonify({
                        "success": False, 
                        "error": f"Cannot access global preferences form. {entity_type.capitalize()} creation aborted to maintain data consistency."
                    }), 500
                
                print("✅ Global preferences pre-check passed")
                
            except Exception as e:
                return jsonify({
                    "success": False, 
                    "error": f"Global preferences pre-check failed: {str(e)}. {entity_type.capitalize()} creation aborted to maintain data consistency."
                }), 500

        # Proceed with entity creation
        csrf_token = get_django_admin_csrf_token(session, entity_type)

        form_data = {
            'csrfmiddlewaretoken': csrf_token,
            'name': name,
            'display_name': name,
            'entity_type': entity_type,
            'meta_data': json.dumps(entity_data.get('meta_data', {})),
            'initial-meta_data': '{}',
            'is_active': 'on',
            '_save': 'Save'
        }
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'Referer': f"{ADD_ENTITY_URL}?_changelist_filters=entity_type%3D{entity_type}",
            'Origin': BASE_URL
        }
        response = session.post(ADD_ENTITY_URL, data=form_data, headers=headers, allow_redirects=False, timeout=15)

        if response.status_code != 302:
            if 'errorlist' in response.text:
                return jsonify({"success": False, "error": f"Validation failed. The name '{name}' may already exist."}), 400
            else:
                return jsonify({"success": False, "error": f"Failed to create entity. Status: {response.status_code}."}), 500

        # Entity created successfully, now update global preferences if needed
        message = f"{entity_type.capitalize()} '{name}' created successfully."
        updated_prefs_data = None
        
        if entity_type in ['property', 'bu']:
            print(f"🔄 Attempting to update global preferences for {entity_type}: {name}")
            updated_prefs_data = update_global_preferences(session, name, entity_type)
            
            if updated_prefs_data:
                message += f" Global preferences were also updated for {entity_type}."
            else:
                # ROLLBACK: Delete the created entity since global preferences update failed
                print(f"❌ Global preferences update failed. Initiating rollback...")
                rollback_success = delete_entity_by_name(session, name, entity_type)
                
                if rollback_success:
                    return jsonify({
                        "success": False, 
                        "error": f"Failed to update global preferences for {entity_type}. {entity_type.capitalize()} creation was rolled back to maintain data consistency."
                    }), 500
                else:
                    return jsonify({
                        "success": False, 
                        "error": f"CRITICAL: {entity_type.capitalize()} '{name}' was created but global preferences update failed AND rollback failed. Manual cleanup required."
                    }), 500

        return jsonify({
            "success": True,
            "message": message,
            "property_data": entity_data,
            "updated_global_preferences": updated_prefs_data
        })

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"success": False, "error": f"An unexpected error occurred: {e}"}), 500

@app.route('/api/get-raw-value', methods=['GET'])
def get_raw_value():
    preference_name = request.args.get('preference', 'sdms_master_data_list')
    username = request.args.get('username')
    password = request.args.get('password')
    if not username or not password:
        return jsonify({"error": "Username and password are required."}), 400

    try:
        session = create_authenticated_session(username, password)
        search_url = f"{BASE_URL}/admin/dynamic_preferences/globalpreferencemodel/?q={quote(preference_name)}"
        resp = session.get(search_url, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'html.parser')
        link = soup.select_one('#result_list th.field-verbose_name a')
        if not link or not link.get('href'):
            return jsonify({"error": f"Preference '{preference_name}' not found."}), 404

        change_page_url = f"{BASE_URL}{link['href']}"
        resp = session.get(change_page_url, timeout=10)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'html.parser')
        
        # This part is different from our script - it reads from a <td>, not a form field.
        td = soup.find('td', {'class': 'field-raw_value'})
        raw_value_str = html.unescape(td.get_text().strip()) if td else ""
        
        # Use the improved parsing function
        raw_value_dict = parse_raw_value_string(raw_value_str)

        return jsonify({
            "preference": preference_name,
            "raw_value": raw_value_dict
        })

    except Exception as e:
        return jsonify({"error": f"Unexpected error: {e}"}), 500

@app.route('/api/submit-data', methods=['POST'])
def submit_data():
    """Endpoint to submit data using Username/Password authentication (session-based)."""
    req_data = request.get_json()
    username = req_data.get('username')
    password = req_data.get('password')
    processed_data = req_data.get('data', [])
    start_date = req_data.get('start_date', datetime.now().strftime('%Y-%m-%d'))
    end_date = req_data.get('end_date', datetime.now().strftime('%Y-%m-%d'))

    if not all([username, password]):
        return jsonify({"success": False, "error": "Username and password are required."}), 400
    if not processed_data:
        return jsonify({"success": False, "error": "No data provided for submission."}), 400

    try:
        print(f"🔐 Authenticating user: {username}")
        # Create authenticated session
        session = create_authenticated_session(username, password)
        print(f"✅ Authentication successful")
        
        # Create CSV content in memory
        csv_buffer = io.StringIO()
        fieldnames = ['date', 'event', 'property', 'page', 'bu', 'supply', 'allocation', 'impressions', 'rate', 'price_type']
        writer = csv.DictWriter(csv_buffer, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(processed_data)
        csv_content = csv_buffer.getvalue()
        csv_buffer.close()
        
        # Add BOM for proper CSV encoding (matching the original curl command)
        csv_content_with_bom = '\ufeff' + csv_content
        
        file_name = f"ingestion_{datetime.now().strftime('%Y%m%d%H%M%S')}.csv"
        
        # Prepare the post_save_args exactly as in the original curl command
        post_save_args = {
            "sdms.utils.create_or_update_calculated_imps": {
                "end_date": end_date, 
                "start_date": start_date
            },
            "sdms.utils.create_or_update_revenue_in_sdms": {
                "end_date": end_date, 
                "start_date": start_date
            }
        }

        # Prepare form data (NOT as files parameter for non-file fields)
        form_data = {
            'file_name': file_name,
            'ingestion_type': 'function_based',
            'function_name': 'sdms_data_ingestion',
            'content_type': '1152',
            'post_save_func_args': json.dumps(post_save_args, separators=(',', ':'))
        }
        
        # Prepare the file data separately
        files = {
            'data_file': (file_name, csv_content_with_bom, 'application/octet-stream')
        }
        
        # Headers using session authentication (no Bearer token needed)
        headers = {
            'Referer': f'{BASE_URL}/phoenix/tools/supplyCenter',
            'Accept': 'application/json, text/plain, */*',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
            'sec-ch-ua': '"Chromium";v="140", "Not=A?Brand";v="24", "Google Chrome";v="140"',
            'sec-ch-ua-mobile': '?0',
            'sec-ch-ua-platform': '"Windows"'
        }
        
        # Add CSRF token if available
        csrf_token = session.cookies.get('csrftoken')
        if csrf_token:
            headers['X-CSRFToken'] = csrf_token
        
        print(f"🔄 Submitting data to: {INGESTION_URL}")
        print(f"📋 Form data: {form_data}")
        print(f"📄 File name: {file_name}")
        print(f"📊 CSV rows: {len(processed_data)}")
        print(f"📅 Date range: {start_date} to {end_date}")
        
        # POST the data using the authenticated session (not requests.post)
        response = session.post(
            INGESTION_URL, 
            data=form_data, 
            files=files, 
            headers=headers, 
            timeout=60
        )
        
        print(f"📤 Response status: {response.status_code}")
        print(f"📤 Response headers: {dict(response.headers)}")
        
        # Handle different response types
        try:
            if response.headers.get('content-type', '').startswith('application/json'):
                response_json = response.json()
                print(f"📤 Response JSON: {response_json}")
            else:
                response_json = {
                    "raw_response": response.text[:500] + "..." if len(response.text) > 500 else response.text,
                    "content_type": response.headers.get('content-type', 'unknown')
                }
                print(f"📤 Response text (first 500 chars): {response.text[:500]}...")
        except Exception as json_error:
            response_json = {
                "error": f"Failed to parse response: {str(json_error)}",
                "raw_response": response.text[:200] + "..." if len(response.text) > 200 else response.text
            }
            print(f"📤 JSON parse error: {json_error}")
        
        # Check for successful submission
        if response.status_code == 200:
            return jsonify({
                "success": True, 
                "message": "Data submitted successfully.", 
                "response": response_json,
                "status_code": response.status_code,
                "submitted_rows": len(processed_data)
            })
        else:
            return jsonify({
                "success": False, 
                "error": f"Submission failed with HTTP {response.status_code}", 
                "response": response_json,
                "status_code": response.status_code
            }), response.status_code

    except requests.exceptions.RequestException as e:
        error_msg = f"Request failed: {str(e)}"
        if hasattr(e, 'response') and e.response is not None:
            try:
                error_response = e.response.json() if e.response.headers.get('content-type', '').startswith('application/json') else e.response.text[:200]
                error_msg += f" - Status: {e.response.status_code}, Response: {error_response}"
            except:
                error_msg += f" - Status: {e.response.status_code}, Response: {e.response.text[:200]}..."
        print(f"❌ {error_msg}")
        return jsonify({"success": False, "error": error_msg}), 500
    except Exception as e:
        error_msg = f"An unexpected error occurred: {str(e)}"
        print(f"❌ {error_msg}")
        traceback.print_exc()
        return jsonify({"success": False, "error": error_msg}), 500

@app.route('/api/submit-data-bearer', methods=['POST'])
def submit_data_bearer():
    """Endpoint to submit data using Bearer Token authentication (original method)."""
    req_data = request.get_json()
    bearer_token = req_data.get('bearer_token')
    processed_data = req_data.get('data', [])
    start_date = req_data.get('start_date', datetime.now().strftime('%Y-%m-%d'))
    end_date = req_data.get('end_date', datetime.now().strftime('%Y-%m-%d'))

    if not bearer_token:
        return jsonify({"success": False, "error": "Bearer token is required."}), 400
    if not processed_data:
        return jsonify({"success": False, "error": "No data provided for submission."}), 400

    try:
        # Create CSV content in memory
        csv_buffer = io.StringIO()
        fieldnames = ['date', 'event', 'property', 'page', 'bu', 'supply', 'allocation', 'impressions', 'rate', 'price_type']
        writer = csv.DictWriter(csv_buffer, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(processed_data)
        csv_content = csv_buffer.getvalue()
        csv_buffer.close()
        
        # Add BOM for proper CSV encoding (matching the curl command format)
        csv_content_with_bom = '\ufeff' + csv_content
        
        file_name = f"ingestion_{datetime.now().strftime('%Y%m%d%H%M%S')}.csv"
        
        # Prepare the post_save_args exactly as in the curl command
        post_save_args = {
            "sdms.utils.create_or_update_calculated_imps": {
                "end_date": end_date, 
                "start_date": start_date
            },
            "sdms.utils.create_or_update_revenue_in_sdms": {
                "end_date": end_date, 
                "start_date": start_date
            }
        }

        # Prepare form data (NOT as files parameter for non-file fields)
        form_data = {
            'file_name': file_name,
            'ingestion_type': 'function_based',
            'function_name': 'sdms_data_ingestion',
            'content_type': '1152',
            'post_save_func_args': json.dumps(post_save_args, separators=(',', ':'))
        }
        
        # Prepare the file data separately
        files = {
            'data_file': (file_name, csv_content_with_bom, 'application/octet-stream')
        }
        
        # Headers matching the curl command
        headers = {
            'Authorization': f'Bearer {bearer_token}',
            'Referer': f'{BASE_URL}/phoenix/tools/supplyCenter',
            'Accept': 'application/json, text/plain, */*',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36',
            'sec-ch-ua': '"Chromium";v="140", "Not=A?Brand";v="24", "Google Chrome";v="140"',
            'sec-ch-ua-mobile': '?0',
            'sec-ch-ua-platform': '"Windows"'
        }
        
        print(f"🔄 Submitting data to: {INGESTION_URL}")
        print(f"📋 Form data: {form_data}")
        print(f"📄 File name: {file_name}")
        print(f"📊 CSV rows: {len(processed_data)}")
        
        # POST the data with proper multipart encoding
        response = requests.post(
            INGESTION_URL, 
            data=form_data, 
            files=files, 
            headers=headers, 
            timeout=60
        )
        
        print(f"📤 Response status: {response.status_code}")
        print(f"📤 Response headers: {dict(response.headers)}")
        
        # Handle different response types
        try:
            response_json = response.json()
            print(f"📤 Response JSON: {response_json}")
        except:
            response_json = {"raw_response": response.text}
            print(f"📤 Response text: {response.text[:500]}...")
        
        if response.status_code == 200:
            return jsonify({
                "success": True, 
                "message": "Data submitted successfully.", 
                "response": response_json,
                "status_code": response.status_code
            })
        else:
            return jsonify({
                "success": False, 
                "error": f"Submission failed with HTTP {response.status_code}", 
                "response": response_json,
                "status_code": response.status_code
            }), response.status_code

    except requests.exceptions.RequestException as e:
        error_msg = f"Request failed: {str(e)}"
        if hasattr(e, 'response') and e.response is not None:
            error_msg += f" - Status: {e.response.status_code}, Response: {e.response.text[:200]}..."
        print(f"❌ {error_msg}")
        return jsonify({"success": False, "error": error_msg}), 500
    except Exception as e:
        error_msg = f"An unexpected error occurred: {str(e)}"
        print(f"❌ {error_msg}")
        traceback.print_exc()
        return jsonify({"success": False, "error": error_msg}), 500

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint for Docker health checks and load balancers"""
    try:
        # Basic health check - you can add more sophisticated checks here
        return jsonify({
            "status": "healthy",
            "service": "Data Ingestion Tool API",
            "timestamp": datetime.now().isoformat(),
            "version": "1.0.0"
        }), 200
    except Exception as e:
        return jsonify({
            "status": "unhealthy",
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }), 500
    
@app.route('/')
def index():
    return render_template('index.html')

# --- 5. RUN SERVER ---
# if __name__ == "__main__":
#     print("Starting Data Conversion Tool API Server...")
#     print("Available Endpoints:")
#     print("  POST /api/get-data")
#     print("  POST /api/add-entity")
#     print("  GET  /api/get-raw-value")
#     print("  POST /api/submit-data")
#     app.run(debug=True, host='0.0.0.0', port=5000)

if __name__ == "__main__":
    import os
    print("Starting Data Conversion Tool API Server...")
    print("Available Endpoints:")
    print("  POST /api/get-data")
    print("  POST /api/add-entity")
    print("  GET  /api/get-raw-value")
    print("  POST /api/submit-data")
    print("  GET  /health")
    
    # Use environment variables for configuration
    debug_mode = os.getenv('FLASK_ENV') == 'development'
    port = int(os.getenv('PORT', 5000))
    host = os.getenv('HOST', '0.0.0.0')  # Important: bind to all interfaces in Docker
    
    app.run(debug=debug_mode, host=host, port=port)
