import pandas as pd
import numpy as np
from datetime import datetime
import re
import os
import logging

class DynamicRateCardParser:
    def __init__(self):
        self.rate_card_data = None
        self.event_structure = {}
        
    def load_rate_card(self, rate_card_file):
        try:
            self.rate_card_data = pd.read_csv(rate_card_file)
            print(f"Loaded rate card with shape: {self.rate_card_data.shape}")
            return True
        except Exception as e:
            print(f"Error loading rate card: {e}")
            return False
    
    def is_empty_or_nan(self, value):
        if pd.isna(value):
            return True
        str_val = str(value).strip()
        return str_val == '' or str_val.lower() in ['nan', 'na', 'null', 'none']

    def parse_rate_card_dynamic(self):
        if self.rate_card_data is None:
            print("Rate card data not loaded")
            return False
        
        first_row = self.rate_card_data.iloc[0]
        column_headers = self.rate_card_data.columns.tolist()
        
        # Handle case where events are column headers
        if column_headers[0] not in ['Properties', 'TOTAL IMPS', 'Rate Card', 'Revenue', 'Pricing Type', 'No of Slots']:
            event_name = column_headers[0]
            if event_name not in ['Unnamed: 0', 'nan', '', 'NaN']:
                if event_name not in self.event_structure:
                    self.event_structure[event_name] = {'properties': {}}
                
                if str(first_row.iloc[0]).strip() == 'Properties':
                    properties = []
                    for i, prop in enumerate(first_row.iloc[1:], 1):
                        if not pd.isna(prop) and str(prop).strip() not in ['nan', '', 'NaN']:
                            prop_name = str(prop).strip()
                            properties.append((prop_name, i))
                    
                    for prop_name, _ in properties:
                        self.event_structure[event_name]['properties'][prop_name] = {}
                    
                    for row_idx in range(1, len(self.rate_card_data)):
                        row = self.rate_card_data.iloc[row_idx]
                        metadata_type = str(row.iloc[0]).strip()
                        
                        if (pd.isna(row.iloc[0]) or 
                            metadata_type in ['nan', '', 'NaN'] or
                            metadata_type not in ['Properties', 'TOTAL IMPS', 'Rate Card', 'Revenue', 'Pricing Type', 'No of Slots']):
                            break
                        
                        if metadata_type in ['TOTAL IMPS', 'Rate Card', 'Revenue', 'Pricing Type', 'No of Slots']:
                            for prop_name, col_idx in properties:
                                if col_idx < len(row):
                                    value = row.iloc[col_idx]
                                    
                                    if metadata_type == 'Pricing Type':
                                        if not pd.isna(value):
                                            pricing_type = str(value).strip().upper()
                                            if pricing_type and pricing_type not in ['NAN', '', 'NONE']:
                                                self.event_structure[event_name]['properties'][prop_name]['pricing_type'] = pricing_type
                                        elif prop_name not in self.event_structure[event_name]['properties'] or 'pricing_type' not in self.event_structure[event_name]['properties'][prop_name]:
                                            self.event_structure[event_name]['properties'][prop_name]['pricing_type'] = 'CPM'
                                    
                                    elif not pd.isna(value) and str(value).strip() not in ['nan', '', 'NaN']:
                                        metadata_key = metadata_type.lower().replace(' ', '_')
                                        if metadata_key == 'rate_card':
                                            metadata_key = 'rate'
                                        elif metadata_key == 'total_imps':
                                            metadata_key = 'total_imps'
                                        elif metadata_key == 'no_of_slots':
                                            metadata_key = 'no_of_slots'
                                        
                                        if metadata_key in ['rate', 'total_imps', 'revenue']:
                                            try:
                                                self.event_structure[event_name]['properties'][prop_name][metadata_key] = float(value)
                                            except:
                                                pass
                                        elif metadata_key == 'no_of_slots':
                                            try:
                                                self.event_structure[event_name]['properties'][prop_name][metadata_key] = int(float(value))
                                            except:
                                                pass
        
        # Process remaining events as regular rows
        rows = []
        for idx, row in self.rate_card_data.iterrows():
            rows.append([str(cell).strip() if not pd.isna(cell) else '' for cell in row])
        
        i = 0
        if column_headers[0] not in ['Properties', 'TOTAL IMPS', 'Rate Card', 'Revenue', 'Pricing Type', 'No of Slots', 'Unnamed: 0']:
            for idx in range(len(rows)):
                if rows[idx][0] not in ['Properties', 'TOTAL IMPS', 'Rate Card', 'Revenue', 'Pricing Type', 'No of Slots', '', 'nan', 'NaN']:
                    i = idx
                    break
        
        while i < len(rows):
            row = rows[i]
            first_col = row[0]
            
            if not first_col or first_col.lower() in ['nan', '', 'na']:
                i += 1
                continue
            
            if first_col not in ['Properties', 'TOTAL IMPS', 'Rate Card', 'Revenue', 'Pricing Type', 'No of Slots']:
                event_name = first_col
                
                if event_name not in self.event_structure:
                    self.event_structure[event_name] = {'properties': {}}
                
                properties = []
                current_row = row
                
                if len(current_row) > 1 and current_row[1] == 'Properties':
                    properties = [(prop, idx + 2) for idx, prop in enumerate(current_row[2:]) 
                                if prop and prop.lower() not in ['nan', '', 'na']]
                    properties_found_same_row = True
                    data_start_row = i + 1
                elif i + 1 < len(rows) and rows[i + 1][0] == 'Properties':
                    properties_row = rows[i + 1]
                    properties = [(prop, idx + 1) for idx, prop in enumerate(properties_row[1:]) 
                                if prop and prop.lower() not in ['nan', '', 'na']]
                    properties_found_same_row = False
                    data_start_row = i + 2
                else:
                    i += 1
                    continue
                
                for prop_name, _ in properties:
                    self.event_structure[event_name]['properties'][prop_name] = {}
                
                data_row_idx = data_start_row
                while data_row_idx < len(rows):
                    data_row = rows[data_row_idx]
                    data_first_col = data_row[0]
                    
                    if (not data_first_col or 
                        data_first_col.lower() in ['nan', '', 'na']):
                        break
                    
                    if (data_first_col not in ['Properties', 'TOTAL IMPS', 'Rate Card', 'Revenue', 'Pricing Type', 'No of Slots'] and
                        data_row_idx > data_start_row):
                        break
                    
                    if data_first_col in ['TOTAL IMPS', 'Rate Card', 'Revenue', 'Pricing Type', 'No of Slots']:
                        column_offset = 2 if properties_found_same_row else 1
                        
                        for prop_name, expected_col_idx in properties:
                            data_col_idx = expected_col_idx if not properties_found_same_row else (column_offset + properties.index((prop_name, expected_col_idx)))
                            
                            if data_col_idx < len(data_row):
                                value = data_row[data_col_idx]
                                
                                if data_first_col == 'Pricing Type':
                                    if value and value.lower() not in ['nan', '', 'na']:
                                        pricing_type = value.upper()
                                        self.event_structure[event_name]['properties'][prop_name]['pricing_type'] = pricing_type
                                    else:
                                        self.event_structure[event_name]['properties'][prop_name]['pricing_type'] = 'CPM'
                                
                                elif value and value.lower() not in ['nan', '', 'na']:
                                    metadata_key = data_first_col.lower().replace(' ', '_')
                                    if metadata_key == 'rate_card':
                                        metadata_key = 'rate'
                                    elif metadata_key == 'total_imps':
                                        metadata_key = 'total_imps'
                                    elif metadata_key == 'no_of_slots':
                                        metadata_key = 'no_of_slots'
                                    
                                    if metadata_key in ['rate', 'total_imps', 'revenue']:
                                        try:
                                            self.event_structure[event_name]['properties'][prop_name][metadata_key] = float(value)
                                        except:
                                            pass
                                    elif metadata_key == 'no_of_slots':
                                        try:
                                            self.event_structure[event_name]['properties'][prop_name][metadata_key] = int(float(value))
                                        except:
                                            pass
                    
                    data_row_idx += 1
                
                i = data_row_idx
            else:
                i += 1
        
        # Final validation: ensure all properties have pricing_type
        for event, event_data in self.event_structure.items():
            for prop, prop_data in event_data['properties'].items():
                if 'pricing_type' not in prop_data:
                    if 'no_of_slots' in prop_data and prop_data['no_of_slots'] > 0:
                        prop_data['pricing_type'] = 'CPD'
                    else:
                        prop_data['pricing_type'] = 'CPM'
        
        return True
    
    def get_rate(self, event, property_name):
        try:
            return self.event_structure[event]['properties'][property_name]['rate']
        except KeyError:
            return None
    
    def get_pricing_type(self, event, property_name):
        try:
            return self.event_structure[event]['properties'][property_name]['pricing_type']
        except KeyError:
            return None
    
    def get_slots(self, event, property_name):
        try:
            return self.event_structure[event]['properties'][property_name]['no_of_slots']
        except KeyError:
            return None
    
    def is_cpd_pricing(self, event, property_name):
        try:
            pricing_type = self.event_structure[event]['properties'][property_name].get('pricing_type', '').upper()
            return pricing_type == 'CPD'
        except KeyError:
            return False


class ImprovedCSVProcessor:
    def __init__(self):
        self.allocation_data = None
        self.imps_plan_data = None
        self.output_data = []
        self.rate_parser = DynamicRateCardParser()
        self.global_date_columns = {}
        self.date_event_mapping = {}
        self.logger = self._setup_logger()
        
    def _setup_logger(self):
        logger = logging.getLogger('ImprovedCSVProcessor')
        logger.setLevel(logging.INFO)
        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)
        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        ch.setFormatter(formatter)
        logger.addHandler(ch)
        return logger
        
    def read_calendar_data(self, file_path: str):
        try:
            df_calendar = pd.read_csv(file_path)
            
            # Find date and event columns
            date_col = None
            event_col = None
            
            for col in df_calendar.columns:
                col_lower = col.lower().strip()
                if col_lower in ['date', 'dates', 'day', 'calendar_date']:
                    date_col = col
                    break
            
            for col in df_calendar.columns:
                col_lower = col.lower().strip()
                if col_lower in ['event', 'events', 'event_name', 'festival', 'occasion']:
                    event_col = col
                    break
            
            if not date_col and len(df_calendar.columns) >= 1:
                date_col = df_calendar.columns[0]
            
            if not event_col and len(df_calendar.columns) >= 2:
                event_col = df_calendar.columns[1]
            
            if not date_col or not event_col:
                return {}
            
            date_event_mapping = {}
            for _, row in df_calendar.iterrows():
                date_value = row[date_col]
                event_value = row[event_col]
                
                if pd.notna(date_value) and pd.notna(event_value):
                    date_str = str(date_value).strip()
                    event_str = str(event_value).strip()
                    
                    date_event_mapping[date_str] = event_str
                    
                    try:
                        for fmt in ['%Y-%m-%d', '%m/%d/%Y', '%d/%m/%Y', '%Y/%m/%d']:
                            try:
                                parsed_date = datetime.strptime(date_str, fmt)
                                date_event_mapping[parsed_date.strftime('%Y-%m-%d')] = event_str
                                date_event_mapping[parsed_date.strftime('%m/%d/%Y')] = event_str
                                date_event_mapping[parsed_date.strftime('%d/%m/%Y')] = event_str
                                break
                            except ValueError:
                                continue
                    except:
                        pass
            
            return date_event_mapping
            
        except Exception as e:
            self.logger.warning(f"Error reading calendar data: {str(e)}")
            return {}
        
    def load_data(self, allocation_file, imps_plan_file, rate_card_file, calendar_file=None):
        try:
            self.allocation_data = pd.read_csv(allocation_file)
            self.imps_plan_data = pd.read_csv(imps_plan_file)
            
            if self.rate_parser.load_rate_card(rate_card_file):
                self.rate_parser.parse_rate_card_dynamic()
            
            try:
                if calendar_file:
                    calendar_file_path = calendar_file
                else:
                    base_dir = os.path.dirname(allocation_file)
                    calendar_file_path = os.path.join(base_dir, 'calendar.csv')
                
                if not os.path.exists(calendar_file_path):
                    self.logger.error(f"❌ CRITICAL ERROR: calendar.csv not found at {calendar_file_path}")
                    raise FileNotFoundError(f"calendar.csv is required but not found at {calendar_file_path}")
                
                self.date_event_mapping = self.read_calendar_data(calendar_file_path)
                if not self.date_event_mapping:
                    self.logger.error("❌ CRITICAL ERROR: No date-event mappings found in calendar.csv")
                    raise ValueError("calendar.csv exists but contains no valid date-event mappings")
                    
            except FileNotFoundError as e:
                self.logger.error(f"❌ PROCESSING STOPPED: {str(e)}")
                raise
            except Exception as e:
                self.logger.error(f"❌ CRITICAL ERROR loading calendar data: {str(e)}")
                raise
            
            return True
        except Exception as e:
            print(f"Error loading data: {e}")
            return False
    
    def normalize_date(self, date_str):
        date_str = str(date_str).strip()
        
        if (date_str == 'nan' or not date_str or 
            date_str.lower() in ['na', 'null', 'none'] or
            len(date_str) < 6):
            return None
        
        formats = [
            '%Y-%m-%d', '%d-%m-%Y', '%m-%d-%Y',
            '%d/%m/%Y', '%m/%d/%Y', '%Y/%m/%d',
            '%d-%b-%Y', '%b-%d-%Y', '%Y-%m-%d %H:%M:%S'
        ]
        
        for fmt in formats:
            try:
                parsed_date = datetime.strptime(date_str, fmt)
                return parsed_date.strftime('%Y-%m-%d')
            except ValueError:
                continue
        
        # Try to extract date from mixed content
        date_pattern = r'(\d{4}-\d{2}-\d{2}|\d{2}-\d{2}-\d{4}|\d{2}/\d{2}/\d{4}|\d{4}/\d{2}/\d{2})'
        match = re.search(date_pattern, date_str)
        if match:
            extracted_date = match.group(1)
            for fmt in formats:
                try:
                    parsed_date = datetime.strptime(extracted_date, fmt)
                    return parsed_date.strftime('%Y-%m-%d')
                except ValueError:
                    continue
        
        return None
    
    def is_empty_or_nan(self, value):
        if pd.isna(value):
            return True
        str_val = str(value).strip()
        return str_val == '' or str_val.lower() in ['nan', 'na', 'null', 'none']
    
    def get_event_for_date_range(self, start_date, end_date):
        if not self.date_event_mapping:
            self.logger.error(f"❌ CRITICAL: No calendar mapping available for date {start_date}")
            return None
            
        calendar_event = self.date_event_mapping.get(start_date)
        if calendar_event:
            return calendar_event
        
        try:
            parsed_date = datetime.strptime(start_date, '%Y-%m-%d')
            for fmt in ['%m/%d/%Y', '%d/%m/%Y', '%d-%m-%Y']:
                formatted_date = parsed_date.strftime(fmt)
                calendar_event = self.date_event_mapping.get(formatted_date)
                if calendar_event:
                    return calendar_event
        except ValueError:
            pass
        
        self.logger.error(f"❌ CRITICAL: No event found in calendar.csv for date {start_date}")
        return None
    
    def is_business_unit_row(self, row_value):
        """Check if a row contains a business unit name."""
        if self.is_empty_or_nan(row_value):
            return False
        
        row_str = str(row_value).strip()
        
        # Skip if it's a property name (starts with OF_)
        if row_str.startswith('OF_'):
            return False
        
        # Skip common header patterns
        skip_patterns = [
            'ALL', 'MSS', 'Total', 'Day ', 'day ', 
            'Monday', 'Tuesday', 'Wednesday', 'Thursday', 
            'Friday', 'Saturday', 'Sunday',
            'Properties', 'Date', 'Event'
        ]
        
        for pattern in skip_patterns:
            if row_str.lower().startswith(pattern.lower()):
                return False
        
        # Skip if it looks like a date
        if self.normalize_date(row_str):
            return False
        
        # If none of the exclusion criteria match, it's likely a BU
        return True
    
    def find_property_sections(self):
        """Find all property sections in the allocation data with better logic."""
        property_sections = []
        
        for idx, row in self.allocation_data.iterrows():
            first_col = str(row.iloc[0]).strip()
            
            if first_col.startswith('OF_'):
                # Find the end of this section
                end_idx = len(self.allocation_data)
                
                # Look for the next property section or end of data
                for next_idx in range(idx + 1, len(self.allocation_data)):
                    if next_idx < len(self.allocation_data):
                        next_first_col = str(self.allocation_data.iloc[next_idx].iloc[0]).strip()
                        if next_first_col.startswith('OF_'):
                            end_idx = next_idx
                            break
                
                property_sections.append({
                    'property': first_col,
                    'start_idx': idx,
                    'end_idx': end_idx
                })
                
                print(f"Found property section: {first_col} (rows {idx}-{end_idx-1})")
        
        return property_sections
    
    def extract_dates_from_section(self, start_idx, end_idx, max_search_rows=5):
        """Extract date columns from a property section with improved logic."""
        date_columns = {}
        
        # Look for date rows in the first few rows of the section
        search_end = min(start_idx + max_search_rows, end_idx, len(self.allocation_data))
        
        for row_idx in range(start_idx, search_end):
            row = self.allocation_data.iloc[row_idx]
            temp_date_columns = {}
            
            # Check each column for dates
            for col_idx in range(len(row)):
                cell_value = str(row.iloc[col_idx]).strip()
                normalized_date = self.normalize_date(cell_value)
                if normalized_date:
                    temp_date_columns[col_idx] = normalized_date
            
            # If we found a good number of dates (likely a date row), use it
            if len(temp_date_columns) >= 3:  # Lowered threshold for better detection
                date_columns = temp_date_columns
                print(f"  Found {len(date_columns)} dates in row {row_idx}")
                break
        
        return date_columns
    
    def validate_allocation_totals(self, property_sections):
        """Validate that allocation totals match the Total row for each property and date."""
        validation_errors = []
        validation_passed = True
        
        print("\n=== ALLOCATION VALIDATION ===")
        
        for section in property_sections:
            property_name = section['property']
            start_idx = section['start_idx']
            end_idx = section['end_idx']
            
            print(f"\nValidating property: {property_name}")
            
            # Extract date columns for this section
            date_columns = self.extract_dates_from_section(start_idx, end_idx)
            if not date_columns:
                if not self.global_date_columns:
                    self.global_date_columns = self.extract_dates_from_section(0, len(self.allocation_data), 20)
                date_columns = self.global_date_columns
            
            if not date_columns:
                error_msg = f"  ❌ No date columns found for {property_name}"
                print(error_msg)
                validation_errors.append(error_msg)
                validation_passed = False
                continue
            
            # Find the Total row for this section
            total_row = None
            total_row_idx = None
            
            for row_idx in range(start_idx + 1, end_idx):
                if row_idx >= len(self.allocation_data):
                    break
                
                row = self.allocation_data.iloc[row_idx]
                first_col = str(row.iloc[0]).strip().lower()
                
                if first_col == 'total':
                    total_row = row
                    total_row_idx = row_idx
                    break
            
            if total_row is None:
                error_msg = f"  ❌ No Total row found for {property_name}"
                print(error_msg)
                validation_errors.append(error_msg)
                validation_passed = False
                continue
            
            # Calculate sum of BU allocations for each date and compare with Total row
            date_validation_passed = True
            
            for col_idx, date in date_columns.items():
                if col_idx >= len(total_row):
                    continue
                
                # Get expected total from Total row
                try:
                    expected_total = float(str(total_row.iloc[col_idx]).strip())
                except (ValueError, TypeError):
                    expected_total = 0
                
                # Calculate actual sum from BU rows
                actual_sum = 0
                bu_count = 0
                
                for row_idx in range(start_idx + 1, end_idx):
                    if row_idx >= len(self.allocation_data) or row_idx == total_row_idx:
                        continue
                    
                    row = self.allocation_data.iloc[row_idx]
                    first_col = str(row.iloc[0]).strip()
                    
                    if not self.is_business_unit_row(first_col):
                        continue
                    
                    if col_idx < len(row):
                        try:
                            allocation_value = str(row.iloc[col_idx]).strip()
                            if allocation_value and allocation_value not in ['nan', '', 'NaN']:
                                allocation = float(allocation_value)
                                actual_sum += allocation
                                bu_count += 1
                        except (ValueError, TypeError):
                            continue
                
                # Compare actual sum with expected total
                if abs(actual_sum - expected_total) > 0.001:  # Allow for small floating point differences
                    error_msg = f"  ❌ {property_name} - Date {date}: Expected {expected_total}, Got {actual_sum} (Difference: {actual_sum - expected_total})"
                    print(error_msg)
                    validation_errors.append(error_msg)
                    validation_passed = False
                    date_validation_passed = False
                else:
                    print(f"  ✅ {property_name} - Date {date}: {actual_sum} (from {bu_count} BUs)")
            
            if date_validation_passed:
                print(f"  ✅ All dates validated for {property_name}")
        
        print(f"\n=== VALIDATION SUMMARY ===")
        if validation_passed:
            print("✅ ALL VALIDATIONS PASSED - Data integrity confirmed")
        else:
            print(f"❌ VALIDATION FAILED - {len(validation_errors)} errors found:")
            for error in validation_errors:
                print(f"   {error}")
            print("\n⚠️  Please fix data issues before proceeding")
        
        return validation_passed, validation_errors
    
    def validate_supply_slots(self, allocation_dict):
        """Validate that supply slots match the sum of BU allocations for CPD properties."""
        validation_errors = []
        validation_passed = True
        
        print("\n=== SUPPLY SLOTS VALIDATION ===")
        
        for event in allocation_dict:
            for property_name in allocation_dict[event]:
                # Only validate CPD properties
                if not self.rate_parser.is_cpd_pricing(event, property_name):
                    continue
                
                supply_slots = self.get_slots_for_property(event, property_name)
                if supply_slots is None:
                    error_msg = f"❌ {event} - {property_name}: No supply slots defined"
                    print(error_msg)
                    validation_errors.append(error_msg)
                    validation_passed = False
                    continue
                
                # Get all dates for this property
                all_dates = set()
                for bu in allocation_dict[event][property_name]:
                    all_dates.update(allocation_dict[event][property_name][bu].keys())
                
                for date in sorted(all_dates):
                    # Calculate sum of BU allocations for this date
                    total_bu_allocation = 0
                    bu_count = 0
                    
                    for bu_name in allocation_dict[event][property_name]:
                        bu_allocation = allocation_dict[event][property_name][bu_name].get(date, 0)
                        if bu_allocation > 0:
                            total_bu_allocation += bu_allocation
                            bu_count += 1
                    
                    # Compare with supply slots
                    if abs(total_bu_allocation - supply_slots) > 0.001:
                        error_msg = f"❌ {event} - {property_name} - {date}: Supply slots {supply_slots}, BU sum {total_bu_allocation} (from {bu_count} BUs)"
                        print(error_msg)
                        validation_errors.append(error_msg)
                        validation_passed = False
                    else:
                        print(f"✅ {event} - {property_name} - {date}: Supply {supply_slots} = BU sum {total_bu_allocation} (from {bu_count} BUs)")
        
        print(f"\n=== SUPPLY VALIDATION SUMMARY ===")
        if validation_passed:
            print("✅ ALL SUPPLY VALIDATIONS PASSED")
        else:
            print(f"❌ SUPPLY VALIDATION FAILED - {len(validation_errors)} errors found:")
            for error in validation_errors:
                print(f"   {error}")
        
        return validation_passed, validation_errors
    
    def extract_allocation_data(self):
        """Extract allocation data with improved section and BU detection."""
        allocation_dict = {}
        
        property_sections = self.find_property_sections()
        
        if not property_sections:
            print("No property sections found!")
            return allocation_dict
        
        # STEP 1: Validate allocation totals before processing
        print("\n" + "="*60)
        print("STEP 1: VALIDATING ALLOCATION DATA INTEGRITY")
        print("="*60)
        
        validation_passed, validation_errors = self.validate_allocation_totals(property_sections)
        
        if not validation_passed:
            print(f"\n❌ CRITICAL ERROR: Data validation failed with {len(validation_errors)} errors")
            print("Please fix the following issues in your allocation data:")
            for i, error in enumerate(validation_errors[:10], 1):  # Show first 10 errors
                print(f"{i}. {error}")
            if len(validation_errors) > 10:
                print(f"... and {len(validation_errors) - 10} more errors")
            
            print("\n⚠️  Processing stopped due to validation failures")
            return allocation_dict
        
        print("\n" + "="*60)
        print("STEP 2: EXTRACTING ALLOCATION DATA")
        print("="*60)
        
        for section in property_sections:
            property_name = section['property']
            start_idx = section['start_idx']
            end_idx = section['end_idx']
            
            print(f"\nProcessing property: {property_name}")
            
            # Extract date columns for this section
            date_columns = self.extract_dates_from_section(start_idx, end_idx)
            
            if not date_columns:
                print(f"  No date columns found for {property_name}, trying global dates")
                # Fallback to global date columns
                if not self.global_date_columns:
                    self.global_date_columns = self.extract_dates_from_section(0, len(self.allocation_data), 20)
                date_columns = self.global_date_columns
            
            if not date_columns:
                print(f"  Warning: No date columns found for {property_name}")
                continue
            
            bu_count = 0
            
            # Process all rows in this section (skip Total row)
            for row_idx in range(start_idx + 1, end_idx):
                if row_idx >= len(self.allocation_data):
                    break
                
                row = self.allocation_data.iloc[row_idx]
                first_col = str(row.iloc[0]).strip()
                
                # Skip Total row
                if first_col.lower() == 'total':
                    continue
                
                # Check if this is a business unit row
                if not self.is_business_unit_row(first_col):
                    continue
                
                bu_name = first_col
                bu_count += 1
                
                print(f"  Processing BU: {bu_name}")
                
                # Process each date column
                for col_idx, date in date_columns.items():
                    if col_idx < len(row):
                        try:
                            allocation_value = str(row.iloc[col_idx]).strip()
                            if allocation_value and allocation_value not in ['nan', '', 'NaN', '0']:
                                allocation = float(allocation_value)
                                if allocation > 0:
                                    # Get event for this date
                                    event_for_date = self.get_event_for_date_range(date, date)
                                    if not event_for_date:
                                        continue
                                    
                                    # Store allocation data
                                    if event_for_date not in allocation_dict:
                                        allocation_dict[event_for_date] = {}
                                    if property_name not in allocation_dict[event_for_date]:
                                        allocation_dict[event_for_date][property_name] = {}
                                    if bu_name not in allocation_dict[event_for_date][property_name]:
                                        allocation_dict[event_for_date][property_name][bu_name] = {}
                                    
                                    allocation_dict[event_for_date][property_name][bu_name][date] = allocation
                                    
                        except (ValueError, TypeError) as e:
                            continue
            
            print(f"  Found {bu_count} business units for {property_name}")
        
        # Print summary
        print(f"\nAllocation Summary:")
        for event in allocation_dict:
            print(f"  Event: {event}")
            for prop in allocation_dict[event]:
                bu_count = len(allocation_dict[event][prop])
                print(f"    Property: {prop} - {bu_count} BUs")
        
        # STEP 3: Validate supply slots for CPD properties
        print("\n" + "="*60)
        print("STEP 3: VALIDATING SUPPLY SLOTS FOR CPD PROPERTIES")
        print("="*60)
        
        supply_validation_passed, supply_errors = self.validate_supply_slots(allocation_dict)
        
        if not supply_validation_passed:
            print(f"\n⚠️  WARNING: Supply slot validation failed with {len(supply_errors)} errors")
            print("Supply slot mismatches found:")
            for i, error in enumerate(supply_errors[:5], 1):  # Show first 5 errors
                print(f"{i}. {error}")
            if len(supply_errors) > 5:
                print(f"... and {len(supply_errors) - 5} more errors")
            print("\n⚠️  Continuing with processing, but please review rate card data")
        
        return allocation_dict
    
    def get_impressions_from_plan(self, date, property_name):
        normalized_date = self.normalize_date(date)
        if not normalized_date:
            return None
        
        for idx, row in self.imps_plan_data.iterrows():
            row_date = self.normalize_date(row['Date'])
            if row_date == normalized_date:
                if property_name in self.imps_plan_data.columns:
                    imps_value = row[property_name]
                    if not pd.isna(imps_value):
                        actual_imps = int(float(imps_value) * 1000000)
                        return actual_imps
        
        return None
    
    def get_rate_for_property(self, event_context, property_name):
        if not self.rate_parser.is_cpd_pricing(event_context, property_name):
            return None
        
        rate = self.rate_parser.get_rate(event_context, property_name)
        return rate
    
    def get_slots_for_property(self, event_context, property_name):
        if not self.rate_parser.is_cpd_pricing(event_context, property_name):
            return None
        
        slots = self.rate_parser.get_slots(event_context, property_name)
        return slots
    
    def calculate_per_slot_metrics(self, total_impressions, supply_slots, rate_per_1000, allocation):
        if supply_slots <= 0:
            return 0, 0
            
        impressions_per_slot = total_impressions // supply_slots
        total_allocated_impressions = impressions_per_slot
        total_rate = int(total_allocated_impressions * rate_per_1000 / 1000)
        
        return total_allocated_impressions, total_rate
    
    def generate_output(self):
        allocation_dict = self.extract_allocation_data()
        
        if not allocation_dict:
            print("No allocation data found!")
            return
        
        print("\n" + "="*60)
        print("STEP 4: GENERATING OUTPUT FOR CPD PROPERTIES")
        print("="*60)
        
        cpd_properties_found = False
        
        for event in allocation_dict:
            for property_name in allocation_dict[event]:
                if not self.rate_parser.is_cpd_pricing(event, property_name):
                    print(f"Skipping {property_name} - Not CPD pricing")
                    continue
                
                cpd_properties_found = True
                print(f"Processing CPD property: {event} - {property_name}")
                
                all_dates = set()
                for bu in allocation_dict[event][property_name]:
                    all_dates.update(allocation_dict[event][property_name][bu].keys())
                
                rate_per_1000 = self.get_rate_for_property(event, property_name)
                supply_slots = self.get_slots_for_property(event, property_name)
                
                if rate_per_1000 is None or supply_slots is None:
                    print(f"  Warning: Missing rate ({rate_per_1000}) or slots ({supply_slots}) for {property_name}")
                    continue
                
                print(f"  Rate: {rate_per_1000}, Supply Slots: {supply_slots}")
                
                for date in sorted(all_dates):
                    total_impressions = self.get_impressions_from_plan(date, property_name)
                    
                    if total_impressions is None:
                        print(f"  Warning: No impressions found for {property_name} on {date}")
                        continue
                    
                    for bu_name in allocation_dict[event][property_name]:
                        bu_allocation = allocation_dict[event][property_name][bu_name].get(date, 0)
                        
                        if bu_allocation > 0:
                            bu_impressions, bu_rate = self.calculate_per_slot_metrics(
                                total_impressions, supply_slots, rate_per_1000, bu_allocation
                            )
                            
                            output_row = {
                                'date': date,  # Keep the YYYY-MM-DD format
                                'event': event,
                                'property': property_name,
                                'bu': bu_name,
                                'allocation': int(bu_allocation),
                                'supply': supply_slots,
                                'price_type': 'CPD',
                                'page': 'OFFER',
                                'impressions': bu_impressions,
                                'rate': bu_rate
                            }
                            
                            self.output_data.append(output_row)
        
        if not cpd_properties_found:
            print("⚠️  No CPD properties found in rate card")
        
        print(f"\n✅ Generated {len(self.output_data)} output rows (CPD only)")
        
        if not self.date_event_mapping:
            self.logger.error("❌ CRITICAL: No calendar mapping available")
            return
    
    def save_output(self, output_file):
        if not self.output_data:
            print("No output data to save!")
            return False
        
        df = pd.DataFrame(self.output_data)
        df.to_csv(output_file, index=False)
        print(f"Output saved to {output_file}")
        print(f"Total rows: {len(df)}")
        
        return True


def main():
    print("Starting improved CSV processing with enhanced allocation detection...")
    processor = ImprovedCSVProcessor()
    
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    input_dir = os.path.join(base_dir, "data", "extract_data", "formatted")
    output_dir = os.path.join(base_dir, "data", "output")
    
    allocation_file = os.path.join(input_dir, "allocation.csv")
    imps_plan_file = os.path.join(input_dir, "hpmpwp.csv")
    rate_card_file = os.path.join(input_dir, "ratecard.csv")
    calendar_file = os.path.join(input_dir, "calendar.csv")
    output_file = os.path.join(output_dir, "hpmpwp-cpd.csv")
    
    try:
        if not processor.load_data(allocation_file, imps_plan_file, rate_card_file, calendar_file):
            print("❌ Failed to load data!")
            return
        
        processor.generate_output()
        processor.save_output(output_file)
        print("✅ Processing completed successfully!")
        
    except FileNotFoundError as e:
        print(f"\n❌ PROCESSING FAILED: {str(e)}")
        return
    except ValueError as e:
        print(f"\n❌ PROCESSING FAILED: {str(e)}")
        return
    except Exception as e:
        print(f"\n❌ UNEXPECTED ERROR: {str(e)}")
        return

if __name__ == "__main__":
    main()