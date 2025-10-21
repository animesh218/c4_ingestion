"""
Google Sheets CSV Processor Module
Handles CSV property mapping using Google Sheets URLs with Service Account authentication.
"""

import os
import re
import pandas as pd
from typing import Any, Dict, Optional
from io import StringIO
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from dotenv import load_dotenv
load_dotenv()

class CSVPropertyMapper:
    """
    Maps property names in CSV files using a reference master sheet.
    Supports Google Sheets URLs with Service Account authentication.

    Attributes:
        input_file: Path to the CSV file to be processed.
        master_file: Path to the master file with the mapping reference OR Google Sheets URL.
        property_sheet_name: Sheet name in the master file with mapping data.
        service_account_file: Path to service account JSON credentials file.
    """

    def __init__(self, input_file: str, master_file: str = None, 
                 property_sheet_name: str = "Property Mapping",
                #  service_account_file: str = r"C:\voiro-f\impstad - Copy (2)\credentials\service-account-key.json"):
                 service_account_file: str = os.getenv('GOOGLE_APPLICATION_CREDENTIALS')):

        self.input_file = input_file
        self.master_file = master_file or input_file
        self.property_sheet_name = property_sheet_name
        self.service_account_file = service_account_file
        self.property_mapping = {}
        self.df_data = None
        self.replacements_log = []  # Track all replacements made
        self.sheets_service = None

    def authenticate_google_sheets(self) -> bool:
        """Authenticate with Google Sheets API using service account."""
        try:
            if not os.path.exists(self.service_account_file):
                raise FileNotFoundError(f"Service account file not found: {self.service_account_file}")
            
            SCOPES = ['https://www.googleapis.com/auth/spreadsheets.readonly']
            credentials = service_account.Credentials.from_service_account_file(
                self.service_account_file, scopes=SCOPES)
            
            self.sheets_service = build('sheets', 'v4', credentials=credentials)
            print(f"✅ Successfully authenticated with Google Sheets API")
            return True
            
        except FileNotFoundError as e:
            print(f"❌ Service account file error: {e}")
            return False
        except Exception as e:
            print(f"❌ Authentication error: {e}")
            return False

    def is_google_sheets_url(self, url: str) -> bool:
        """Check if the provided URL is a Google Sheets URL."""
        google_sheets_patterns = [
            r'docs\.google\.com/spreadsheets',
            r'drive\.google\.com/.*spreadsheets',
        ]
        return any(re.search(pattern, url) for pattern in google_sheets_patterns)

    def extract_spreadsheet_id(self, url: str) -> Optional[str]:
        """Extract the spreadsheet ID from Google Sheets URL."""
        sheet_id_patterns = [
            r'/spreadsheets/d/([a-zA-Z0-9-_]+)',
            r'[?&]id=([a-zA-Z0-9-_]+)',
        ]
        
        for pattern in sheet_id_patterns:
            match = re.search(pattern, url)
            if match:
                return match.group(1)
        
        return None

    def extract_sheet_name(self, url: str) -> Optional[str]:
        """Extract sheet name/gid from Google Sheets URL."""
        # Try to extract gid
        gid_match = re.search(r'[#&]gid=([0-9]+)', url)
        if gid_match:
            return gid_match.group(1)
        return None

    def load_from_google_sheets(self, url: str) -> pd.DataFrame:
        """Load data from Google Sheets URL using Service Account authentication."""
        try:
            # Authenticate if not already done
            if self.sheets_service is None:
                if not self.authenticate_google_sheets():
                    raise Exception("Failed to authenticate with Google Sheets API")
            
            # Extract spreadsheet ID
            spreadsheet_id = self.extract_spreadsheet_id(url)
            if not spreadsheet_id:
                raise ValueError("Could not extract spreadsheet ID from URL")
            
            # Get spreadsheet metadata to find sheet name
            spreadsheet = self.sheets_service.spreadsheets().get(
                spreadsheetId=spreadsheet_id
            ).execute()
            
            # Try to get specific sheet by gid or use property_sheet_name or first sheet
            sheet_name = None
            gid = self.extract_sheet_name(url)
            
            if gid:
                # Find sheet by gid
                for sheet in spreadsheet.get('sheets', []):
                    if str(sheet['properties']['sheetId']) == gid:
                        sheet_name = sheet['properties']['title']
                        break
            
            # If no gid or sheet not found, try property_sheet_name
            if not sheet_name:
                sheet_names = [sheet['properties']['title'] for sheet in spreadsheet.get('sheets', [])]
                if self.property_sheet_name in sheet_names:
                    sheet_name = self.property_sheet_name
                else:
                    # Use first sheet
                    sheet_name = sheet_names[0] if sheet_names else 'Sheet1'
            
            print(f"📊 Reading sheet: '{sheet_name}'")
            
            # Read the sheet data
            result = self.sheets_service.spreadsheets().values().get(
                spreadsheetId=spreadsheet_id,
                range=sheet_name
            ).execute()
            
            values = result.get('values', [])
            
            if not values:
                raise Exception("No data found in the sheet")
            
            # Convert to DataFrame
            df = pd.DataFrame(values[1:], columns=values[0])
            
            print(f"✅ Successfully loaded {len(df)} rows from Google Sheets")
            return df
            
        except HttpError as e:
            error_message = f"HTTP error occurred: {e}"
            if e.resp.status == 403:
                error_message += "\n⚠️  Access denied! Make sure the Google Sheet is shared with the service account."
                error_message += "\n📧 Share the sheet with: voiro-gsheet-exporter@voiro-dev.iam.gserviceaccount.com"
                error_message += "\n   (Grant 'Viewer' access in Google Sheets sharing settings)"
            raise Exception(error_message)
        except Exception as e:
            raise Exception(f"Error loading from Google Sheets: {e}")

    def load_property_mapping(self) -> bool:
        """Load property mappings from the master file (Excel, CSV, or Google Sheets)."""
        try:
            # Check if master file is a Google Sheets URL
            if self.is_google_sheets_url(self.master_file):
                df_mapping = self.load_from_google_sheets(self.master_file)
            # Check if master file is Excel
            elif self.master_file.endswith(('.xlsx', '.xls')):
                df_mapping = pd.read_excel(self.master_file, sheet_name=self.property_sheet_name)
            # Assume CSV file
            else:
                df_mapping = pd.read_csv(self.master_file)
            
            required_cols = {"Property Name", "Voiro Property Names"}

            if not required_cols.issubset(df_mapping.columns):
                raise ValueError("Missing required columns in the mapping sheet. Required: 'Property Name' and 'Voiro Property Names'")

            for _, row in df_mapping.iterrows():
                if pd.notna(row["Property Name"]) and pd.notna(row["Voiro Property Names"]):
                    normalized_key = str(row["Property Name"]).strip().lower()
                    self.property_mapping[normalized_key] = str(row["Voiro Property Names"]).strip()

            print(f"✅ Loaded {len(self.property_mapping)} property mappings")
            return True

        except Exception as e:
            print(f"❌ Error loading property mapping: {e}")
            return False

    @staticmethod
    def normalize_text(text: str) -> str:
        """Normalize text for comparison."""
        return str(text).strip().lower() if pd.notna(text) else ""

    def replace_text_in_cell(self, cell_value: Any, row_idx: int = None, col_name: str = None) -> Any:
        """Replace text in a cell if it matches a property mapping."""
        if cell_value is None or cell_value == '':
            return cell_value

        original_text = str(cell_value)
        normalized_text = self.normalize_text(original_text)

        # Skip if empty after normalization
        if not normalized_text:
            return cell_value

        # Exact match
        if normalized_text in self.property_mapping:
            replacement = self.property_mapping[normalized_text]
            if row_idx is not None and col_name is not None:
                self.replacements_log.append({
                    'row': row_idx,
                    'column': col_name,
                    'original': original_text,
                    'replacement': replacement,
                    'match_type': 'exact'
                })
            return replacement

        # Partial match - check if any property name exists within the text
        for property_name, voiro_name in self.property_mapping.items():
            if property_name in normalized_text:
                # Use case-insensitive replacement while preserving original case structure
                pattern = re.compile(re.escape(property_name), re.IGNORECASE)
                replacement = pattern.sub(voiro_name, original_text)
                if replacement != original_text:
                    if row_idx is not None and col_name is not None:
                        self.replacements_log.append({
                            'row': row_idx,
                            'column': col_name,
                            'original': original_text,
                            'replacement': replacement,
                            'match_type': 'partial'
                        })
                    return replacement

        return cell_value

    def process_dataframe(self, df: pd.DataFrame) -> int:
        """Process all cells in a DataFrame for replacements."""
        replacements = 0
        
        # Clear previous replacements log
        self.replacements_log = []
        
        # Process each cell in the DataFrame (including headers)
        # First process column headers
        original_columns = df.columns.tolist()
        new_columns = []
        for col in original_columns:
            new_col = self.replace_text_in_cell(col, row_idx="Header", col_name="Column Name")
            new_columns.append(new_col)
            if new_col != col:
                replacements += 1
        
        # Rename columns if any changes were made
        if new_columns != original_columns:
            df.columns = new_columns
        
        # Process each cell in the DataFrame data
        for col in df.columns:
            for idx in df.index:
                original_value = df.at[idx, col]
                new_value = self.replace_text_in_cell(original_value, row_idx=idx+1, col_name=col)
                if new_value != original_value:
                    df.at[idx, col] = new_value
                    replacements += 1
        
        return replacements

    def process_csv_file(self, output_file: str = None) -> str:
        """Process entire CSV file and apply property mapping."""
        if not self.load_property_mapping():
            return None

        try:
            # Read CSV file with proper handling
            self.df_data = pd.read_csv(self.input_file, dtype=str, na_filter=False)
            print(f"📊 Loaded CSV with {len(self.df_data)} rows and {len(self.df_data.columns)} columns")

            # Process the data (including headers and all cells)
            total_replacements = self.process_dataframe(self.df_data)
            print(f"📝 CSV processing: {total_replacements} replacements made")

            # Generate output filename if not provided
            if output_file is None:
                base_name = os.path.splitext(os.path.basename(self.input_file))[0]
                output_file = os.path.join(os.path.dirname(self.input_file), f"{base_name}.csv")

            # Save the processed CSV with proper formatting
            self.df_data.to_csv(output_file, index=False, na_rep='')

            # Display replacement summary
            self.display_replacements_summary()

            print(f"\n✅ Property mapping complete!")
            print(f"Total replacements: {total_replacements}")
            print(f"Mapped file saved to: {output_file}")

            return output_file

        except Exception as e:
            print(f"❌ Error processing CSV file: {e}")
            return None

    def preview_mappings(self, limit: int = 10):
        """Preview first few property mappings."""
        if not self.property_mapping and not self.load_property_mapping():
            return

    def preview_csv_data(self, rows: int = 5):
        """Preview first few rows of CSV data."""
        if self.df_data is None:
            try:
                self.df_data = pd.read_csv(self.input_file, dtype=str, na_filter=False)
            except Exception as e:
                print(f"❌ Error reading CSV: {e}")
                return

        print(f"\n📊 CSV Data Preview (first {rows} rows)")
        print("-" * 50)
        print(self.df_data.head(rows))
        print(f"\nColumns: {list(self.df_data.columns)}")
        print(f"Total rows: {len(self.df_data)}")

    def analyze_csv_content(self):
        """Analyze CSV content for potential matches before processing."""
        if self.df_data is None:
            try:
                self.df_data = pd.read_csv(self.input_file, dtype=str, na_filter=False)
            except Exception as e:
                print(f"❌ Error reading CSV: {e}")
                return

        if not self.property_mapping:
            print("❌ No property mappings loaded.")
            return

        print(f"\n🔍 Analyzing CSV content for potential matches...")
        print("-" * 60)
        
        potential_matches = []
        
        # Check headers
        for col in self.df_data.columns:
            normalized_col = self.normalize_text(col)
            for prop_name in self.property_mapping.keys():
                if prop_name in normalized_col or normalized_col in prop_name:
                    potential_matches.append({
                        'location': 'Header',
                        'text': col,
                        'property': prop_name,
                        'replacement': self.property_mapping[prop_name]
                    })
        
        # Check first few rows of data
        for idx in range(min(10, len(self.df_data))):
            for col in self.df_data.columns:
                cell_value = str(self.df_data.at[idx, col])
                normalized_cell = self.normalize_text(cell_value)
                for prop_name in self.property_mapping.keys():
                    if prop_name in normalized_cell:
                        potential_matches.append({
                            'location': f'Row {idx+1}, Column {col}',
                            'text': cell_value,
                            'property': prop_name,
                            'replacement': self.property_mapping[prop_name]
                        })

    def display_replacements_summary(self, limit: int = 20):
        """Display a summary of all replacements made."""
        if not self.replacements_log:
            print("\n📋 No replacements were made.")
            return

        print(f"\n📋 Replacements Summary ({len(self.replacements_log)} total)")
        print("=" * 80)
        
        # Group by replacement type
        exact_matches = [r for r in self.replacements_log if r['match_type'] == 'exact']
        partial_matches = [r for r in self.replacements_log if r['match_type'] == 'partial']
        
        if partial_matches:
            print(f"\n🔍 Partial Matches ({len(partial_matches)}):")
            print("-" * 50)
            for i, replacement in enumerate(partial_matches[:limit]):
                row_display = f"Row {replacement['row']}" if isinstance(replacement['row'], int) else str(replacement['row'])
                print(f"{i+1:2d}. {row_display}, Column '{replacement['column']}'")
                print(f"    '{replacement['original']}' → '{replacement['replacement']}'")
            
            if len(partial_matches) > limit:
                print(f"    ... and {len(partial_matches) - limit} more partial matches")

    def save_replacements_log(self, output_file: str = None):
        """Save the replacements log to a CSV file."""
        if not self.replacements_log:
            print("No replacements to save.")
            return None

        if output_file is None:
            base_name = os.path.splitext(os.path.basename(self.input_file))[0]
            output_file = os.path.join(os.path.dirname(self.input_file), f"{base_name}_replacements_log.csv")

        try:
            df_log = pd.DataFrame(self.replacements_log)
            df_log.to_csv(output_file, index=False)
            print(f"📝 Replacements log saved to: {output_file}")
            return output_file
        except Exception as e:
            print(f"❌ Error saving replacements log: {e}")
            return None


class CSVProcessorPipeline:
    """Runs a pipeline to apply CSV property mapping on a folder."""

    # def __init__(self, input_folder: str, master_file: str, output_folder: str,
    #              property_sheet_name: str = "Property Mapping",
    #             #  service_account_file: str = r"C:\voiro-f\impstad - Copy (2)\credentials\service-account-key.json", **kwargs):
    #              service_account_file: str = os.getenv('GOOGLE_APPLICATION_CREDENTIALS')):
                
    #     self.input_folder = input_folder
    #     self.master_file = master_file
    #     self.output_folder = output_folder
    #     self.property_sheet_name = property_sheet_name
    #     self.service_account_file = service_account_file
class CSVProcessorPipeline:
    """Runs a pipeline to apply CSV property mapping on a folder."""

    def __init__(self, input_folder: str, master_file: str, output_folder: str,
                 property_sheet_name: str = "Property Mapping",
                 service_account_file: str = None):  # Change default to None
                
        self.input_folder = input_folder
        self.master_file = master_file
        self.output_folder = output_folder
        self.property_sheet_name = property_sheet_name
        
        # Resolve service account path with fallback
        if service_account_file is None:
            service_account_file = os.getenv('GOOGLE_APPLICATION_CREDENTIALS')
        if service_account_file is None:
            # Fallback to default location
            service_account_file = os.path.join(
                os.path.dirname(__file__), 
                '..', '..', 
                'credentials', 
                'service-account-key.json'
            )
        
        self.service_account_file = service_account_file

    def validate_input_files(self) -> bool:
        """Ensure required files exist."""
        if not os.path.exists(self.input_folder):
            print(f"❌ Input folder not found: {self.input_folder}")
            return False
        
        # For Google Sheets URLs, check service account file exists
        mapper = CSVPropertyMapper("dummy", self.master_file, self.property_sheet_name, 
                                   self.service_account_file)
        if mapper.is_google_sheets_url(self.master_file):
            if not os.path.exists(self.service_account_file):
                print(f"❌ Service account file not found: {self.service_account_file}")
                print(f"⚠️  Please ensure '{self.service_account_file}' exists in the project directory")
                return False
        else:
            if not os.path.exists(self.master_file):
                print(f"❌ Master file not found: {self.master_file}")
                return False
        
        return True

    def process(self) -> bool:
        """Run full pipeline: validation → mapping for each CSV → save"""
        if not self.validate_input_files():
            return False

        csv_files = [f for f in os.listdir(self.input_folder) if f.lower().endswith(".csv")]
        if not csv_files:
            print("❌ No CSV files found in input folder.")
            return False

        print(f"\n📂 Found {len(csv_files)} CSV files to process.")

        for csv_file in csv_files:
            input_path = os.path.join(self.input_folder, csv_file)
            output_mapped_file = os.path.join(self.output_folder, f"{os.path.splitext(csv_file)[0]}.csv")
            output_log_file = os.path.join(self.output_folder, f"{os.path.splitext(csv_file)[0]}_log.csv")

            print(f"\n📑 Processing: {csv_file}")

            mapper = CSVPropertyMapper(input_path, self.master_file, 
                                      self.property_sheet_name, self.service_account_file)
            mapper.preview_mappings()
            mapper.analyze_csv_content()
            mapped_path = mapper.process_csv_file(output_mapped_file)

            if not mapped_path:
                print(f"❌ Failed mapping for: {csv_file}")
                continue

            print(f"✅ Done: {csv_file}")

        print("\n✅ All CSV files processed.")
        return True

def format_csv_file(input_file: str, master_file: str,
                   output_file: str = None, property_sheet: str = "Sheet1",
                #    service_account_file: str = r"C:\voiro-f\impstad - Copy (2)\credentials\service-account-key.json"):
                     service_account_file: str = os.getenv('GOOGLE_APPLICATION_CREDENTIALS')):
    """Standalone utility to apply mapping to a CSV file."""
    mapper = CSVPropertyMapper(input_file, master_file, property_sheet, service_account_file)
    return mapper.process_csv_file(output_file)

# Example usage
if __name__ == "__main__":
    from mainn import DataPipelineController
    
    # Get paths from DataPipelineController
    controller = DataPipelineController()

    # Example configuration
    config = {
        'input_folder': os.path.join(controller.base_path, "data", "output"),
        'master_file': "https://docs.google.com/spreadsheets/d/14JDO56zkEqtmr2WsaEYuQQfztq8jgMWcGZR9Hkqzci0/edit?gid=0#gid=0",
        'output_folder': os.path.join(controller.base_path, "data", "processed"),
        'property_sheet_name': "Sheet1",
        # 'service_account_file': r"C:\voiro-f\impstad - Copy (2)\credentials\service-account-key.json"
    }
    
    os.makedirs(config['output_folder'], exist_ok=True)
    
    pipeline = CSVProcessorPipeline(**config)
    success = pipeline.process()
    
    print("\n✅ All processing completed!" if success else "\n❌ Processing failed.")