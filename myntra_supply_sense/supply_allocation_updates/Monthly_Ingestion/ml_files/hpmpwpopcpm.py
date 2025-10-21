import pandas as pd
import numpy as np
from pathlib import Path
from datetime import datetime
import logging

class CPMEventProcessor:
    def __init__(self, base_data_path,output_file_path):
        """Initialize with base data path"""
        self.base_path = Path(base_data_path)
        self.output_file_path = Path(output_file_path)
        self.overall_data = None
        self.property_mapping = None
        self.rate_card_data = {}
        self.date_event_mapping = {}
        self.logger = self._setup_logger()
        self.load_all_data()
            
    def _setup_logger(self):
        """Setup logger"""
        logger = logging.getLogger('CPMEventProcessor')
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            ch = logging.StreamHandler()
            ch.setLevel(logging.INFO)
            formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
            ch.setFormatter(formatter)
            logger.addHandler(ch)
        return logger

    def load_calendar_data(self):
        """Load calendar data and create date-to-event mapping"""
        calendar_file = self.base_path / 'calendar.csv'
        if not calendar_file.exists():
            raise FileNotFoundError(f"❌ CRITICAL: 'calendar.csv' required but not found at {calendar_file}")
        
        df_calendar = pd.read_csv(calendar_file)
        self.logger.info(f"Calendar CSV columns: {df_calendar.columns.tolist()}")
        
        # Find date and event columns
        date_col = next((col for col in df_calendar.columns 
                        if col.lower().strip() in ['date', 'dates', 'day', 'calendar_date']), 
                       df_calendar.columns[0] if len(df_calendar.columns) >= 1 else None)
        
        event_col = next((col for col in df_calendar.columns 
                         if col.lower().strip() in ['event', 'events', 'event_name', 'festival', 'occasion']), 
                        df_calendar.columns[1] if len(df_calendar.columns) >= 2 else None)
        
        if not date_col or not event_col:
            raise ValueError(f"❌ CRITICAL: Could not identify date/event columns in calendar.csv. Available: {df_calendar.columns.tolist()}")
        
        # Parse and create mapping
        df_calendar['parsed_date'] = pd.to_datetime(df_calendar[date_col], errors='coerce')
        valid_dates = df_calendar.dropna(subset=['parsed_date'])
        
        if valid_dates.empty:
            raise ValueError("❌ CRITICAL: No valid dates in calendar.csv")
        
        date_event_mapping = {}
        for _, row in valid_dates.iterrows():
            if pd.notna(row[event_col]):
                standard_date = row['parsed_date'].strftime('%Y-%m-%d')
                event_name = str(row[event_col]).strip()
                date_event_mapping[standard_date] = event_name
        
        if not date_event_mapping:
            raise ValueError("❌ CRITICAL: No valid date-event mappings in calendar.csv")
        
        self.date_event_mapping = date_event_mapping
        self.logger.info(f"✅ Loaded {len(date_event_mapping)} date-event mappings")

    def load_and_validate_property_mapping(self):
        """Load property mapping with comprehensive validation"""
        mapping_file = self.base_path / "property.csv"
        if not mapping_file.exists():
            print(f"⚠️  Property mapping file not found: {mapping_file}")
            return None
        
        self.property_mapping = pd.read_csv(mapping_file)
        print(f"📋 Property mapping loaded: {len(self.property_mapping)} mappings")
        
        # Validate required columns
        required_cols = ['Property Name', 'Voiro Property Names']
        missing_cols = [col for col in required_cols if col not in self.property_mapping.columns]
        if missing_cols:
            raise ValueError(f"❌ CRITICAL: Missing columns in property.csv: {missing_cols}")
        
        # Clean and validate mapping data
        self.property_mapping['Property Name'] = self.property_mapping['Property Name'].astype(str).str.strip().str.replace('\n', '')
        self.property_mapping['Voiro Property Names'] = self.property_mapping['Voiro Property Names'].astype(str).str.strip()
        
        # Remove empty mappings
        valid_mappings = self.property_mapping[
            (self.property_mapping['Property Name'] != '') & 
            (self.property_mapping['Property Name'] != 'nan') &
            (self.property_mapping['Voiro Property Names'] != '') & 
            (self.property_mapping['Voiro Property Names'] != 'nan')
        ]
        
        if len(valid_mappings) == 0:
            raise ValueError("❌ CRITICAL: No valid property mappings found in property.csv")
        
        self.property_mapping = valid_mappings
        print(f"✅ Valid property mappings: {len(self.property_mapping)}")
        return self.property_mapping

    def apply_property_mapping_with_validation(self):
        """
        MODIFIED: Keep BOTH original property names AND add Voiro mapped names
        This creates duplicate columns so rate card can reference either name
        """
        if self.property_mapping is None:
            print("⚠️  No property mapping available, using original column names")
            return
        
        # Create mapping dictionary (excluding 'Total' columns)
        mapping_dict = {}
        for _, row in self.property_mapping.iterrows():
            old_name = row['Property Name']
            new_name = row['Voiro Property Names']
            
            if old_name.lower() != 'total':  # Skip Total columns
                mapping_dict[old_name] = new_name
        
        # Get original data columns (excluding system columns)
        system_cols = ['Date', 'Event', 'Day', 'Date_Standard', 'Calendar_Event', 'Original_Event']
        data_columns = [col for col in self.overall_data.columns if col not in system_cols]
        
        print(f"🔍 Original data columns to map: {len(data_columns)}")
        print(f"🔍 Available mappings: {len(mapping_dict)}")
        
        # Track mapping results
        unmapped_properties = []
        mapped_properties = []
        columns_to_add = {}  # Will store: voiro_name -> original_column_name
        
        # Check each data column
        for col in data_columns:
            if col.strip().lower() == 'total':
                continue  # Skip Total columns
            elif col in mapping_dict:
                # This column has a mapping - we'll add the Voiro name as a new column
                voiro_name = mapping_dict[col]
                columns_to_add[voiro_name] = col
                mapped_properties.append(col)
            else:
                # Property not found in mapping
                unmapped_properties.append(col)
        
        # Report mapping results
        print(f"✅ Successfully mapped: {len(mapped_properties)} properties")
        print(f"⚠️  Unmapped properties: {len(unmapped_properties)}")
        
        if unmapped_properties:
            print(f"⚠️  WARNING: The following properties have no mapping:")
            for prop in unmapped_properties:
                print(f"   - '{prop}'")
        
        # Add new columns with Voiro names (copies of original columns)
        print(f"🔄 Adding {len(columns_to_add)} Voiro-named columns...")
        for voiro_name, original_col in columns_to_add.items():
            if voiro_name not in self.overall_data.columns:
                # Create new column with Voiro name, copying data from original
                self.overall_data[voiro_name] = self.overall_data[original_col]
                print(f"   ✅ Added: '{voiro_name}' (copy of '{original_col}')")
            else:
                print(f"   ⚠️  Skipped: '{voiro_name}' already exists")
        
        print(f"✅ Property mapping applied - now have BOTH original and Voiro names")
        print(f"📊 Total columns after mapping: {len(self.overall_data.columns)}")

    def get_cpm_properties_from_rate_card(self, event_name, event_data):
        """Extract CPM properties from rate card data"""
        try:
            for pricing_key in ["Pricing Type", "pricing_type", "PRICING_TYPE"]:
                if pricing_key in event_data:
                    pricing_data = event_data[pricing_key]
                    return [prop for prop, ptype in pricing_data.items() 
                           if str(ptype).strip().upper() == 'CPM']
            return []
        except Exception as e:
            self.logger.warning(f"Error extracting CPM properties for {event_name}: {e}")
            return []

    def validate_cpm_properties_comprehensive(self):
        """
        MODIFIED: Comprehensive validation that checks BOTH original property names 
        AND mapped Voiro names against data columns
        """
        print("\n🔍 Validating CPM properties (checking both original and mapped names)...")
        
        all_issues = []
        total_properties_checked = 0
        
        # Create reverse mapping: Voiro name -> Original name
        reverse_mapping = {}
        if self.property_mapping is not None:
            for _, row in self.property_mapping.iterrows():
                voiro_name = row['Voiro Property Names']
                original_name = row['Property Name']
                reverse_mapping[voiro_name] = original_name
        
        # Get all available columns in data
        available_columns = set(self.overall_data.columns)
        
        for event_name, event_data in self.rate_card_data.items():
            cpm_properties = self.get_cpm_properties_from_rate_card(event_name, event_data)
            total_properties_checked += len(cpm_properties)
            
            for prop in cpm_properties:
                # Check if property exists either:
                # 1. As the Voiro name (mapped column)
                # 2. As the original name (if mapping wasn't applied)
                original_prop_name = reverse_mapping.get(prop, None)
                
                # Property is valid if EITHER the Voiro name OR original name exists
                property_found = (
                    prop in available_columns or 
                    (original_prop_name and original_prop_name in available_columns)
                )
                
                if not property_found:
                    all_issues.append({
                        'event': event_name,
                        'property': prop,
                        'original_name': original_prop_name,
                        'issue': 'MISSING_COLUMN',
                        'description': f'Property not found (checked: "{prop}" and "{original_prop_name}")'
                    })
                    continue
                
                # Determine which column name to use for data validation
                column_to_check = prop if prop in available_columns else original_prop_name
                
                # Check if property has valid data for this event
                event_rows = self.overall_data[self.overall_data["Calendar_Event"] == event_name]
                if not event_rows.empty:
                    prop_data = pd.to_numeric(event_rows[column_to_check], errors='coerce')
                    if prop_data.isna().all() or (prop_data == 0).all():
                        all_issues.append({
                            'event': event_name,
                            'property': prop,
                            'original_name': original_prop_name,
                            'column_used': column_to_check,
                            'issue': 'NO_VALID_DATA',
                            'description': f'Property has no valid non-zero values (checked column: "{column_to_check}")'
                        })
        
        # Report validation results
        print(f"📊 Validation Summary:")
        print(f"   Total properties checked: {total_properties_checked}")
        print(f"   Issues found: {len(all_issues)}")
        
        if all_issues:
            print(f"\n❌ CPM Property Validation Issues:")
            
            # Group issues by type
            missing_columns = [issue for issue in all_issues if issue['issue'] == 'MISSING_COLUMN']
            no_data_issues = [issue for issue in all_issues if issue['issue'] == 'NO_VALID_DATA']
            
            if missing_columns:
                print(f"\n🚫 Missing Columns ({len(missing_columns)}):")
                for issue in missing_columns:
                    print(f"   Event: {issue['event']} | Rate Card Property: {issue['property']} | Original: {issue['original_name']}")
            
            if no_data_issues:
                print(f"\n📊 No Valid Data ({len(no_data_issues)}):")
                for issue in no_data_issues:
                    print(f"   Event: {issue['event']} | Property: {issue['property']} | Column checked: {issue['column_used']}")
            
            # Only raise error for missing columns (critical), warn for no data
            if missing_columns:
                missing_details = "\n".join([
                    f"{issue['event']} -> Rate Card: {issue['property']}, Original: {issue['original_name']}" 
                    for issue in missing_columns
                ])
                raise ValueError(
                    f"❌ CRITICAL: {len(missing_columns)} CPM properties missing after checking both original and mapped names.\n"
                    f"{missing_details}\n"
                    f"💡 SOLUTION: Ensure these properties exist in either:\n"
                    f"   1. hpmpwp.csv with the original name, OR\n"
                    f"   2. hpmpwp.csv with the Voiro mapped name, OR\n"
                    f"   3. Add proper mapping in property.csv"
                )
            
            if no_data_issues:
                print("⚠️  Warning: Some properties have no valid data but processing will continue")
        else:
            print("✅ All CPM properties validated successfully")

    def load_all_data(self):
        """Load all required data files with comprehensive validation"""
        print("🔄 Loading data files...")
        
        # 1. Load calendar mapping (MANDATORY)
        try:
            self.load_calendar_data()
            print(f"✅ Calendar loaded: {len(self.date_event_mapping)} mappings")
        except Exception as e:
            print(f"{e}")
            print("💥 PROCESSING STOPPED: calendar.csv is mandatory")
            raise SystemExit("Process terminated due to missing calendar.csv")
        
        # 2. Load main data
        print("📊 Loading hpmpwp.csv...")
        self.overall_data = pd.read_csv(self.base_path / "hpmpwp.csv")
        
        # Process dates and apply calendar mapping
        if 'Date' not in self.overall_data.columns:
            raise ValueError("❌ CRITICAL: 'Date' column not found in hpmpwp.csv")
        
        self.overall_data['Date'] = pd.to_datetime(self.overall_data['Date'], errors='coerce')
        self.overall_data = self.overall_data.dropna(subset=['Date'])
        self.overall_data['Date_Standard'] = self.overall_data['Date'].dt.strftime('%Y-%m-%d')
        
        # Apply calendar event mapping
        self.overall_data['Calendar_Event'] = self.overall_data['Date_Standard'].map(self.date_event_mapping)
        matched_count = self.overall_data['Calendar_Event'].notna().sum()
        
        print(f"📅 Mapped {matched_count}/{len(self.overall_data)} records to calendar events")
        
        # Use original event as fallback
        self.overall_data['Original_Event'] = self.overall_data['Event']
        self.overall_data['Calendar_Event'] = self.overall_data['Calendar_Event'].fillna(self.overall_data['Event'])
        self.overall_data['Date'] = self.overall_data['Date'].dt.date
        
        # 3. Load rate card first (needed for validation)
        print("💰 Loading ratecard.csv...")
        rate_df = pd.read_csv(self.base_path / "ratecard.csv", header=None).fillna("")
        self.rate_card_data = self.parse_rate_card(rate_df)
        
        # 4. Load and validate property mapping
        try:
            self.load_and_validate_property_mapping()
            self.apply_property_mapping_with_validation()
            self.validate_cpm_properties_comprehensive()  # NOW checks both columns!
        except Exception as e:
            print(f"❌ Property mapping error: {e}")
            raise
        
        print(f"✅ Data loading complete: {self.overall_data.shape[0]} records, {len(self.rate_card_data)} events")
        
        # Show available events for processing
        available_events = self.get_processable_events()
        print(f"🚀 Events ready for processing: {available_events}")

    def get_processable_events(self):
        """Get list of events that can be processed"""
        calendar_events = self.overall_data['Calendar_Event'].unique()
        available_events = []
        
        for calendar_event in calendar_events:
            rate_card_events = [e for e in self.rate_card_data.keys() if e.upper() == calendar_event.upper()]
            if rate_card_events:
                rate_card_event = rate_card_events[0]
                cpm_props = self.get_cpm_properties_from_rate_card(rate_card_event, self.rate_card_data[rate_card_event])
                if cpm_props:
                    available_events.append(calendar_event)
        
        return available_events

    def parse_rate_card(self, df):
        """Parse rate card data efficiently"""
        events = {}
        i = 0
        
        while i < len(df):
            current_row = df.iloc[i]
            
            # Skip empty rows
            if all(str(x).strip() == "" or pd.isna(x) for x in current_row):
                i += 1
                continue
            
            # Check for event header
            first_col = str(current_row[0]).strip()
            rest_empty = all(str(x).strip() == "" or pd.isna(x) for x in current_row[1:])
            
            if first_col and rest_empty:
                event_name = first_col.upper()
                i += 1
                
                # Skip empty lines and get properties
                while i < len(df) and all(str(x).strip() == "" or pd.isna(x) for x in df.iloc[i]):
                    i += 1
                
                if i >= len(df):
                    break
                
                # Get properties from header
                header_row = df.iloc[i]
                properties = [str(header_row.iloc[col_idx]).strip() 
                            for col_idx in range(2, len(header_row))
                            if str(header_row.iloc[col_idx]).strip() and not pd.isna(header_row.iloc[col_idx])]
                
                i += 1
                event_metrics = {}
                
                # Parse metrics
                while i < len(df):
                    metric_row = df.iloc[i]
                    metric_label = str(metric_row.iloc[0]).strip()
                    
                    if not metric_label or (metric_label and all(str(x).strip() == "" or pd.isna(x) for x in metric_row[1:])):
                        break
                    
                    # Extract values
                    values = []
                    for prop_idx in range(len(properties)):
                        col_idx = 2 + prop_idx
                        value = metric_row.iloc[col_idx] if col_idx < len(metric_row) else ""
                        values.append("" if pd.isna(value) or str(value).strip() == "" else value)
                    
                    if properties:
                        event_metrics[metric_label] = dict(zip(properties, values))
                    
                    i += 1
                
                if event_metrics:
                    events[event_name] = event_metrics
            else:
                i += 1
        
        return events
    
    def get_cpm_properties(self, event):
        """Get CPM properties for an event"""
        return self.get_cpm_properties_from_rate_card(event.upper(), self.rate_card_data.get(event.upper(), {}))
    
    def get_rate(self, event, property_name):
        """Get rate for property"""
        try:
            return float(self.rate_card_data[event.upper()]["Rate Card"][property_name])
        except:
            return 0.0
    
    # page mapped with both the cols otherwise unknown
    def get_page_mapping(self, property_name):
        """
        MODIFIED: Get page mapping for a property by checking BOTH
        'Voiro Property Names' and the original 'Property Name'.
        """
        if self.property_mapping is None:
            return 'Unknown'
        
        try:
            # Create a boolean mask to check for the property_name in either column
            prop_name_stripped = property_name.strip()
            mask = (
                (self.property_mapping['Voiro Property Names'].str.strip() == prop_name_stripped) |
                (self.property_mapping['Property Name'].str.strip() == prop_name_stripped)
            )
            
            matching_row = self.property_mapping[mask]
            
            if not matching_row.empty:
                # Look for any common variation of the 'Page' column name
                for page_col in ['Page', 'page', 'PAGE', 'Page Name', 'page_name']:
                    if page_col in self.property_mapping.columns:
                        # Get the page value from the first matched row
                        page_value = matching_row[page_col].iloc[0]
                        return str(page_value).strip() if pd.notna(page_value) else 'Unknown'
            
            # If no match is found or no 'Page' column exists
            return 'Unknown'
        except Exception as e:
            self.logger.warning(f"Error getting page mapping for '{property_name}': {e}")
            return 'Unknown'
    
    def convert_percentage_to_decimal(self, value):
        """Convert percentage string to decimal"""
        if pd.isna(value) or value == '':
            return 0.0
        
        value_str = str(value).strip()
        if value_str.endswith('%'):
            try:
                return float(value_str.rstrip('%')) / 100.0
            except:
                return 0.0
        
        try:
            return float(value_str)
        except:
            return 0.0
    
    def load_target_data(self, event_name):
        """Load and process target allocation data"""
        target_file = self.base_path / f"TARGET_{event_name.upper()}.csv"
        if not target_file.exists():
            target_file = self.base_path / "TARGET.csv"
        
        if not target_file.exists():
            return pd.DataFrame()
        
        target_df = pd.read_csv(target_file)
        
        # Find and rename BU column
        bu_cols = ['APRIL', 'BU', 'BUSINESS_UNIT', 'bu']
        for col in bu_cols:
            if col in target_df.columns:
                target_df.rename(columns={col: 'bu'}, inplace=True)
                break
        
        if 'bu' not in target_df.columns:
            return pd.DataFrame()
        
        # Remove display columns and Total BU entries
        target_df = target_df.drop(columns=['Display', '%'], errors='ignore')
        target_df = target_df[~target_df['bu'].astype(str).str.strip().str.upper().eq('TOTAL')]
        
        if target_df.empty:
            return pd.DataFrame()
        
        # Melt and convert percentages
        target_melted = pd.melt(target_df, id_vars=['bu'], var_name='property', 
                              value_name=f'{event_name.lower()}_percent_allocation')
        
        allocation_col = f'{event_name.lower()}_percent_allocation'
        target_melted[allocation_col] = target_melted[allocation_col].apply(self.convert_percentage_to_decimal)
        
        return target_melted[target_melted[allocation_col] > 0]
    
    def process_event(self, calendar_event_name):
        """Process a single calendar event"""
        print(f"\n{'='*50}")
        print(f"🔄 PROCESSING: {calendar_event_name}")
        print(f"{'='*50}")
        
        # Get CPM properties and validate
        cpm_properties = self.get_cpm_properties(calendar_event_name)
        if not cpm_properties:
            print(f"❌ No CPM properties for {calendar_event_name}")
            return None
        
        # Get event data
        event_data = self.overall_data[self.overall_data['Calendar_Event'] == calendar_event_name].copy()
        if event_data.empty:
            print(f"❌ No data for {calendar_event_name}")
            return None
        
        # Check available CPM properties in data
        available_cpm = [p for p in cpm_properties if p in event_data.columns]
        if not available_cpm:
            print(f"❌ No matching CPM properties in data")
            return None
        
        # Process data
        keep_cols = ['Date', 'Calendar_Event', 'Original_Event'] + available_cpm
        event_data = event_data[keep_cols]
        
        melted = event_data.melt(
            id_vars=['Date', 'Calendar_Event', 'Original_Event'],
            var_name='property',
            value_name='original_impressions'
        )
        
        melted['original_impressions'] = pd.to_numeric(melted['original_impressions'], errors='coerce').fillna(0)
        melted['rate'] = melted['property'].apply(lambda p: self.get_rate(calendar_event_name, p))
        
        # Filter valid data
        melted = melted[(melted['rate'] > 0) & (melted['original_impressions'] > 0)]
        if melted.empty:
            print(f"❌ No valid data after filtering")
            return None
        
        # Calculate base metrics
        melted['base_supply'] = (melted['original_impressions'] * 1000000).astype(int)
        
        # Load and apply target data
        target_data = self.load_target_data(calendar_event_name)
        
        if not target_data.empty:
            merged = pd.merge(melted, target_data, on='property', how='left')
            allocation_col = f'{calendar_event_name.lower()}_percent_allocation'
            
            if allocation_col in merged.columns and len(merged[merged[allocation_col] > 0]) > 0:
                merged = merged[merged[allocation_col] > 0].copy()
                merged['allocation'] = (merged['base_supply'] * merged[allocation_col]).astype(int)
            else:
                merged['allocation'] = merged['base_supply']
                merged['bu'] = 'Unknown'
        else:
            merged = melted.copy()
            merged['allocation'] = merged['base_supply']
            merged['bu'] = 'Unknown'
        
        # Calculate supply aggregation
        supply_agg = merged.groupby(['property', 'Date'])['allocation'].sum().reset_index()
        supply_agg.rename(columns={'allocation': 'supply'}, inplace=True)
        merged = pd.merge(merged, supply_agg, on=['property', 'Date'], how='left')
        
        # Create final output
        final_data = merged[['Date', 'Calendar_Event', 'property', 'bu', 'allocation', 'supply', 'rate']].copy()
        final_data.rename(columns={'Date': 'date', 'Calendar_Event': 'event'}, inplace=True)
        
        # Add required fields
        final_data['price_type'] = 'CPM'
        final_data['impressions'] = 0
        final_data['page'] = final_data['property'].apply(self.get_page_mapping)
        final_data['date'] = final_data['date'].astype(str)
        
        print(f"✅ Processed {len(final_data)} records for {calendar_event_name}")
        return final_data
    
    def process_all_events(self):
        """Process all available events"""
        available_events = self.get_processable_events()
        print(f"\n🚀 Processing {len(available_events)} events: {available_events}")
        
        all_data = []
        successful, failed = [], []
        
        for event in available_events:
            try:
                result = self.process_event(event)
                if result is not None and not result.empty:
                    all_data.append(result)
                    successful.append(event)
                else:
                    failed.append(event)
            except Exception as e:
                print(f"❌ Error processing {event}: {e}")
                failed.append(event)
        
        # Print summary and save results
        print(f"\n{'='*60}")
        print(f"📊 PROCESSING SUMMARY")
        print(f"{'='*60}")
        print(f"✅ Successful: {len(successful)} - {successful}")
        print(f"❌ Failed: {len(failed)} - {failed}")
        
        if all_data:
            combined = pd.concat(all_data, ignore_index=True)
            
            # output_file_path = r"C:\voiro-f\ingestion_project\Monthly_Ingestion\data\output\hpmpwpopcpm_output.csv"
            # output_file = Path(output_file_path)
            # output_file.parent.mkdir(parents=True, exist_ok=True)
            # combined.to_csv(output_file, index=False)
            # print(f"\n🎉 SUCCESS! Report saved: {output_file}")
            # print(f"📊 Total records: {len(combined)}")
            # print(f"🏢 Unique properties: {combined['property'].nunique()}")
            # print(f"📅 Date range: {combined['date'].min()} to {combined['date'].max()}")
            
            self.output_file_path.parent.mkdir(parents=True, exist_ok=True)
            combined.to_csv(self.output_file_path, index=False)
            print(f"\n🎉 SUCCESS! Report saved: {self.output_file_path}")
                       
            return combined
        else:
            print("❌ No events processed successfully")
            return pd.DataFrame()
        
def main():
    BASE_DATA_PATH = r"C:\voiro-f\ingestion_project\Monthly_Ingestion\data\extract_data\formatted"
    # OUTPUT_FILE_PATH = "/app/Monthly_Ingestion/data/output/hpmpwp-cpm.csv"
    OUTPUT_FILE_PATH = r"C:\voiro-f\ingestion_project\Monthly_Ingestion\data\output\hpmpwpopcpm_output.csv"
    try:
        # processor = CPMEventProcessor(BASE_DATA_PATH)
        processor = CPMEventProcessor(
            base_data_path=BASE_DATA_PATH, 
            output_file_path=OUTPUT_FILE_PATH
        )
        return processor.process_all_events()
    except SystemExit as e:
        print(f"💥 Process terminated: {e}")
        return None
    except Exception as e:
        print(f"💥 Unexpected error: {e}")
        import traceback
        traceback.print_exc()
        return None

if __name__ == "__main__":
    main()