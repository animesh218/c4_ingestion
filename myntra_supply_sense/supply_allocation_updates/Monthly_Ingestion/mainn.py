import os
import sys
import traceback
from datetime import datetime
import subprocess
import pandas as pd
import shutil
import json
from pathlib import Path
from typing import Optional, List, Dict, Tuple
import logging
import sys
sys.stdout.reconfigure(encoding='utf-8')

# Add current directory to path to ensure imports work
sys.path.append(str(Path(__file__).parent.absolute()))

# Import all your processing modules
try:
    from ml_files.extract_data import (
        smart_clean_all_csv_files,
        validate_date_conversions,
        process_single_sheet,
        process_all_csv_files
    )
    from ml_files.beauty import BeautyReportGenerator
    from ml_files.category import DataProcessor, ProcessingConfig
    from ml_files.fixed_property import transform_input_data_to_csv
    from ml_files.hp_targeting import HPTargetingProcessor
    from ml_files.hpmpwpopcpd import ImprovedCSVProcessor
    from ml_files.hpmpwpopcpm import CPMEventProcessor
    from ml_files.format.sheet_formatter import CSVProcessorPipeline
    from ml_files.format.calendar_format import process_event_data
    from ml_files.pla import process_data_with_csv_file
    from ml_files.revenue_checker import validate_processed_sheets
    from ml_files.format.bu_mapper import BUProcessorPipeline

except ImportError as e:
    print(f"⚠️ Import warning: {e}")
    print("Some modules may not be available. Please check your file names and imports.")


class DataPipelineController:
    """Controls the execution of the entire data processing pipeline"""

    def __init__(self, 
                 sheet_url: Optional[str] = None, 
                 master_data_url: Optional[str] = None, 
                 service_account_file: Optional[str] = None,
                 base_path: Optional[Path] = None):
        """
        Initialize the Data Pipeline Controller.
        
        Args:
            sheet_url: Primary Google Sheets URL
            master_data_url: Master data Google Sheets URL
            service_account_file: Path to service account JSON file
            base_path: Base directory for data processing (defaults to ./data)
        """
        # Setup base paths using pathlib
        if base_path is None:
            self.base_path = Path(__file__).parent / "data"
        else:
            self.base_path = Path(base_path)
            
        self.input_path = self.base_path / "extract_data" / "formatted"
        self.output_path = self.base_path / "output"
        self.processed_path = self.base_path / "processed"

        # Ensure output directories exist
        self.output_path.mkdir(parents=True, exist_ok=True)
        self.processed_path.mkdir(parents=True, exist_ok=True)
        
        # Default Google Sheets URLs
        self.sheet_url = sheet_url or "https://docs.google.com/spreadsheets/d/1rCr60gsHelTG9y_zMrvP3RIAOjLROF77gRF6sfFSsNI/edit?gid=444258963#gid=444258963"
        self.master_data_url = master_data_url or "https://docs.google.com/spreadsheets/d/14JDO56zkEqtmr2WsaEYuQQfztq8jgMWcGZR9Hkqzci0/edit?gid=0#gid=0"

        # Service account configuration - check in proper order
        self.service_account_file = self._resolve_service_account_path(service_account_file)

        # Pipeline execution log
        self.execution_log = []
        self.start_time = datetime.now()

        # Define available processing steps
        self.AVAILABLE_PROCESSING_STEPS = {
            'pla': ('PLA Processing', self.run_plasdb_processing),
            'beauty': ('Beauty Processing', self.run_beauty_processing),
            'category': ('Category Processing', self.run_category_processing),
            'fixed_property': ('Fixed Property Processing', self.run_fixed_property_processing),
            'hp_targeting': ('HP Targeting Processing', self.run_hp_targeting_processing),
            'hpmpwp_cpd': ('HPMPWP CPD Processing', self.run_hpmpwp_cpd_processing),
            'hpmpwp_cpm': ('HPMPWP CPM Processing', self.run_hpmpwp_cpm_processing)
        }

        # Define critical steps that must succeed for final processing
        self.CRITICAL_STEPS = {
            'beauty': 'Beauty Processing',
            'hpmpwp_cpd': 'HPMPWP CPD Processing'
        }

        # Map steps to required sheets for selective extraction
        self.STEP_SHEET_MAP = {
            'pla': ['plasdb', 'PLA'],
            'beauty': ['beauty'],
            'category': ['category'],
            'fixed_property': ['fixed_property'],
            'hp_targeting': ['hp_targeting'],
            'hpmpwp_cpd': ['hpmpwp', 'hpmpwp-cpd', 'ratecard', 'allocation'],
            'hpmpwp_cpm': ['hpmpwp-cpm','hpmpwp','ratecard','Target_*']
        }

    def _resolve_service_account_path(self, service_account_file: Optional[str]) -> Path:
        """
        Resolve service account file path in proper priority order.
        
        Priority:
        1. Explicitly provided parameter
        2. Environment variable
        3. Default location in credentials folder
        """
        # 1. Check if explicitly provided
        if service_account_file:
            path = Path(service_account_file)
            if path.exists():
                return path
            else:
                print(f"⚠️ Warning: Provided service account file not found: {path}")
        
        # 2. Check environment variable
        env_key = os.environ.get('GOOGLE_SERVICE_ACCOUNT_KEY')
        if env_key:
            path = Path(env_key)
            if path.exists():
                return path
            else:
                print(f"⚠️ Warning: Environment variable points to non-existent file: {path}")
        
        # 3. Fall back to default location
        default_path = Path(__file__).parent / 'credentials' / 'service-account-key.json'
        return default_path

    def log_step(self, step_name: str, status: str, message: str = "", error: Exception = None):
        """Log pipeline execution steps"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_entry = {
            'step': step_name,
            'status': status,
            'timestamp': timestamp,
            'message': message,
            'error': str(error) if error else None
        }
        self.execution_log.append(log_entry)

        # Print to console
        status_icons = {
            "SUCCESS": "✅",
            "FAILED": "❌",
            "RUNNING": "⏳",
            "WARNING": "⚠️",
            "INFO": "ℹ️"
        }
        icon = status_icons.get(status, "•")
        
        print(f"{icon} [{timestamp}] {step_name}: {status}")
        if message:
            print(f"  └─ {message}")
        if error:
            print(f"  └─ ERROR: {error}")

    def check_dependencies(self) -> bool:
        """Check if required files and directories exist"""
        self.log_step("Dependency Check", "RUNNING")
        
        # Check for service account file
        if not self.service_account_file.exists():
            self.log_step("Dependency Check", "FAILED", 
                          f"Service account file not found: {self.service_account_file}")
            self._print_service_account_instructions()
            return False
        
        # Verify service account file is valid JSON
        try:
            with open(self.service_account_file, 'r') as f:
                creds_data = json.load(f)
                if 'client_email' not in creds_data:
                    self.log_step("Dependency Check", "FAILED", 
                                  "Invalid service account file: missing client_email")
                    return False
                self.log_step("Dependency Check", "INFO",
                             f"Service Account Email: {creds_data['client_email']}")
        except json.JSONDecodeError as e:
            self.log_step("Dependency Check", "FAILED", 
                          f"Invalid JSON in service account file: {e}")
            return False
        except Exception as e:
            self.log_step("Dependency Check", "FAILED", 
                          f"Error reading service account file: {e}")
            return False
        
        # Check required paths
        required_paths = [self.input_path, self.output_path]
        missing_paths = [path for path in required_paths if not path.exists()]

        if missing_paths:
            self.log_step("Dependency Check", "FAILED", 
                         f"Missing paths: {[str(p) for p in missing_paths]}")
            return False

        self.log_step("Dependency Check", "SUCCESS", "All required dependencies found")
        return True

    def _print_service_account_instructions(self):
        """Print instructions for setting up service account"""
        print("\n" + "="*60)
        print("📋 SERVICE ACCOUNT SETUP INSTRUCTIONS:")
        print("="*60)
        print("1. Place your service-account-key.json file at:")
        print(f"   {self.service_account_file}")
        print("\n2. OR set environment variable:")
        print("   export GOOGLE_SERVICE_ACCOUNT_KEY=/path/to/key.json")
        print("\n3. Share Google Sheets with service account email:")
        print("   - Open your JSON key file")
        print("   - Find the 'client_email' field")
        print("   - Share each Google Sheet with this email (Editor access)")
        print("="*60 + "\n")

    def cleanup_directories(self) -> bool:
        """Clean up output and processed directories before pipeline run"""
        self.log_step("Cleanup", "RUNNING", "Clearing directories for fresh run...")
        
        directories_to_clean = [
            (self.processed_path, "processed"),
            (self.output_path, "output")
        ]
        
        # for dir_path, dir_name in directories_to_clean:
        #     try:
        #         if dir_path.exists():
        #             shutil.rmtree(dir_path)
        #             self.log_step("Cleanup", "INFO", f"Removed {dir_name} directory")
                
        #         dir_path.mkdir(parents=True, exist_ok=True)
        #         self.log_step("Cleanup", "INFO", f"Recreated {dir_name} directory")

        for dir_path, dir_name in directories_to_clean:
            try:
                if dir_path.exists():
                    # Retry mechanism for Windows file locks
                    import time
                    max_retries = 3
                    for attempt in range(max_retries):
                        try:
                            shutil.rmtree(dir_path)
                            self.log_step("Cleanup", "INFO", f"Removed {dir_name} directory")
                            break
                        except (OSError, PermissionError) as e:
                            if attempt < max_retries - 1:
                                self.log_step("Cleanup", "WARNING", 
                                            f"Retry {attempt + 1}/{max_retries} for {dir_name}: {e}")
                                time.sleep(1)  # Wait 1 second before retry
                            else:
                                # Last attempt - try to clear contents instead
                                self.log_step("Cleanup", "WARNING", 
                                            f"Could not remove {dir_name}, clearing contents instead")
                                for item in dir_path.iterdir():
                                    try:
                                        if item.is_file():
                                            item.unlink()
                                        elif item.is_dir():
                                            shutil.rmtree(item)
                                    except Exception as inner_e:
                                        self.log_step("Cleanup", "WARNING", 
                                                    f"Could not remove {item.name}: {inner_e}")
                
                dir_path.mkdir(parents=True, exist_ok=True)
                self.log_step("Cleanup", "INFO", f"Recreated {dir_name} directory")
            except Exception as e:
                self.log_step("Cleanup", "FAILED", 
                             f"Error cleaning {dir_name} directory: {e}")
                return False
        
        self.log_step("Cleanup", "SUCCESS", "All directories cleaned successfully")
        return True

    def cleanup_partial_outputs(self):
        """Clean up partial output files after critical failure"""
        self.log_step("Cleanup", "RUNNING", "Removing partial output files...")
        try:
            if self.output_path.exists():
                for file_path in self.output_path.iterdir():
                    try:
                        if file_path.is_file():
                            file_path.unlink()
                    except Exception as e:
                        self.log_step("Cleanup", "WARNING", f"Could not remove {file_path.name}: {e}")
            self.log_step("Cleanup", "SUCCESS", "Partial outputs cleaned")
        except Exception as e:
            self.log_step("Cleanup", "WARNING", f"Cleanup failed: {e}")

    def run_extract_data(self, selected_steps: Optional[List[str]] = None) -> bool:
        """Extract data from Google Sheets - only sheets needed for selected steps"""
        self.log_step("Extract Data", "RUNNING", "Fetching data from Google Sheets...")
        try:
            # Get valid sheet URLs
            sheet_urls = [url for url in [self.sheet_url, self.master_data_url] if url]

            # Default: extract all sheets
            all_sheets = [
                "calendar", "beauty", "fixed_property", "plasdb", "hp_targeting",
                "category", "hpmpwp", "ratecard", "allocation", "target_*", "property",
                "hpmpwp-cpd", "hpmpwp-cpm", "monetised", "monetised_zeroslot", "pca", "PLA", "BU Mapping"
            ]
            
            # If selective mode, only extract needed sheets
            if selected_steps:
                # Always include mandatory sheets
                mandatory_sheets = ["calendar", "property", "BU Mapping"]
                
                required_sheets = set(mandatory_sheets)
                for step in selected_steps:
                    if step in self.STEP_SHEET_MAP:
                        required_sheets.update(self.STEP_SHEET_MAP[step])
                
                sheets_to_extract = list(required_sheets)
                self.log_step("Extract Data", "INFO", 
                             f"Selective mode: extracting {len(sheets_to_extract)} sheets: {', '.join(sheets_to_extract)}")
            else:
                sheets_to_extract = all_sheets
                self.log_step("Extract Data", "INFO", "Full mode: extracting all sheets")

            all_extracted_files = []
            for i, sheet_url in enumerate(sheet_urls, 1):
                self.log_step("Extract Data", "RUNNING", 
                              f"Processing Sheet {i}/{len(sheet_urls)}")
                extracted_files = process_single_sheet(
                    sheet_url, 
                    str(self.input_path),  # Convert Path to string for compatibility
                    sheets_to_extract,
                    str(self.service_account_file)
                )
                all_extracted_files.extend(extracted_files)

            if not all_extracted_files:
                self.log_step("Extract Data", "FAILED", 
                              "No files extracted. Check if sheets are shared with service account.")
                return False

            self.log_step("Extract Data", "RUNNING", "Standardizing date formats...")
            process_all_csv_files(str(self.input_path))
            
            self.log_step("Extract Data", "RUNNING", "Smart cleaning all CSV files...")
            smart_clean_all_csv_files(str(self.input_path))
            
            self.log_step("Extract Data", "RUNNING", "Validating date conversions...")
            validate_date_conversions(str(self.input_path))
            
            self.log_step("Extract Data", "SUCCESS", 
                          f"Extracted and processed {len(all_extracted_files)} files")
            return True
            
        except Exception as e:
            self.log_step("Extract Data", "FAILED", error=e, 
                          message="Check if Google Sheets are shared with service account.")
            traceback.print_exc()
            return False

    def run_calendar_processing(self) -> bool:
        """Step 2: Process calendar event data and update file"""
        self.log_step("Calendar Processing", "RUNNING")
        try:
            csv_file = self.input_path / "calendar.csv"
            if not csv_file.exists():
                self.log_step("Calendar Processing", "FAILED", f"File not found: {csv_file}")
                return False
            
            self.log_step("Calendar Processing", "RUNNING", f"Processing file: {csv_file}")
            processed_df = process_event_data(str(csv_file), verbose=True)
            processed_df.to_csv(csv_file, index=False)
            self.log_step("Calendar Processing", "SUCCESS", "Calendar data processed and saved.")
            return True
        except Exception as e:
            self.log_step("Calendar Processing", "FAILED", error=e, 
                         message="Error during calendar processing.")
            return False

    def run_plasdb_processing(self) -> bool:
        """Step 3: Process plasdb data using the WorkflowManager"""
        self.log_step("PLA Processing", "RUNNING")
        try:
            main_data_file = self.input_path / "plasdb.csv"
            events_file = self.input_path / "calendar.csv"
            
            if not main_data_file.exists() or not events_file.exists():
                self.log_step("PLA Processing", "FAILED", "Required input files not found.")
                return False
            
            success = process_data_with_csv_file(
                str(main_data_file), 
                str(events_file),
                str(self.output_path)
            )
            
            if success:
                self.log_step("PLA Processing", "SUCCESS", "PLA data processed successfully.")
                return True
            else:
                self.log_step("PLA Processing", "FAILED", 
                             "The processing function returned a failure status.")
                return False
        except Exception as e:
            self.log_step("PLA Processing", "FAILED", error=e, 
                         message="An error occurred during PLA processing.")
            return False

    def run_beauty_processing(self) -> bool:
        """Step 4: Process beauty data"""
        self.log_step("Beauty Processing", "RUNNING")
        try:
            generator = BeautyReportGenerator()
            generator.generate_beauty_report()
            
            expected_output = self.output_path / "beauty.csv"
            if expected_output.exists():
                self.log_step("Beauty Processing", "SUCCESS", 
                             f"Output file created: {expected_output}")
                return True
            else:
                self.log_step("Beauty Processing", "FAILED", 
                             f"Expected output file not found: {expected_output}")
                return False
        except Exception as e:
            self.log_step("Beauty Processing", "FAILED", error=e)
            return False

    def run_category_processing(self) -> bool:
        """Step 5: Process category data"""
        self.log_step("Category Processing", "RUNNING")
        try:
            property_csv = self.input_path / "property.csv"
            
            config = ProcessingConfig(
                input_file=str(self.input_path / "category.csv"),
                output_file=str(self.output_path / "category.csv"),
                mapping_file=str(property_csv) if property_csv.exists() else None,
                folder_dir=None
            )
            
            processor = DataProcessor(config)
            result_df = processor.process()
            
            if not result_df.empty:
                self.log_step("Category Processing", "SUCCESS", f"Processed {len(result_df)} rows")
                return True
            else:
                self.log_step("Category Processing", "FAILED", "No output generated")
                return False
        except Exception as e:
            self.log_step("Category Processing", "FAILED", error=e)
            return False

    def run_fixed_property_processing(self) -> bool:
        """Step 6: Process fixed property data"""
        self.log_step("Fixed Property Processing", "RUNNING")
        try:
            input_filename = self.input_path / "fixed_property.csv"
            calendar_filename = self.input_path / "calendar.csv"
            
            if not input_filename.exists():
                self.log_step("Fixed Property Processing", "FAILED", 
                             f"Input file not found: {input_filename}")
                return False
            if not calendar_filename.exists():
                self.log_step("Fixed Property Processing", "FAILED", 
                             f"Calendar file not found: {calendar_filename}")
                return False
            
            df, csv_file = transform_input_data_to_csv(str(input_filename), str(calendar_filename))
            self.log_step("Fixed Property Processing", "SUCCESS", f"Output saved to: {csv_file}")
            return True
        except Exception as e:
            self.log_step("Fixed Property Processing", "FAILED", error=e)
            return False

    def run_hp_targeting_processing(self) -> bool:
        """Step 7: Process HP targeting data"""
        self.log_step("HP Targeting Processing", "RUNNING")
        try:
            processor = HPTargetingProcessor(str(self.input_path), str(self.output_path))
            success = processor.run()
            
            if success:
                self.log_step("HP Targeting Processing", "SUCCESS")
                return True
            else:
                self.log_step("HP Targeting Processing", "FAILED", "Processor returned False")
                return False
        except Exception as e:
            self.log_step("HP Targeting Processing", "FAILED", error=e)
            return False

    def run_hpmpwp_cpd_processing(self) -> bool:
        """Step 8: Process HPMPWP CPD data"""
        self.log_step("HPMPWP CPD Processing", "RUNNING")
        try:
            processor = ImprovedCSVProcessor()
            
            allocation_file = self.input_path / "allocation.csv"
            imps_plan_file = self.input_path / "hpmpwp.csv"
            rate_card_file = self.input_path / "ratecard.csv"
            calendar_file = self.input_path / "calendar.csv"
            output_file = self.output_path / "hpmpwp-cpd.csv"
            
            if not processor.load_data(
                str(allocation_file), 
                str(imps_plan_file), 
                str(rate_card_file), 
                str(calendar_file)
            ):
                self.log_step("HPMPWP CPD Processing", "FAILED", "Failed to load data")
                return False
            
            processor.generate_output()
            processor.save_output(str(output_file))
            
            if output_file.exists():
                self.log_step("HPMPWP CPD Processing", "SUCCESS", 
                             f"Output file created: {output_file}")
                return True
            else:
                self.log_step("HPMPWP CPD Processing", "FAILED", 
                             f"Expected output file not found: {output_file}")
                return False
        except Exception as e:
            self.log_step("HPMPWP CPD Processing", "FAILED", error=e)
            return False

    # def run_hpmpwp_cpm_processing(self) -> bool:
    #     """Step 9: Process HPMPWP CPM data"""
    #     self.log_step("HPMPWP CPM Processing", "RUNNING")
    #     try:
    #         processor = CPMEventProcessor(str(self.input_path))
    #         result = processor.process_all_events()
            
    #         if result is not None:
    #             self.log_step("HPMPWP CPM Processing", "SUCCESS")
    #             return True
    #         else:
    #             self.log_step("HPMPWP CPM Processing", "FAILED", "Process returned None")
    #             return False
    #     except Exception as e:
    #         self.log_step("HPMPWP CPM Processing", "FAILED", error=e)
    #         return False

    def run_hpmpwp_cpm_processing(self) -> bool:
        """Step 9: Process HPMPWP CPM data"""
        self.log_step("HPMPWP CPM Processing", "RUNNING")
        try:
            # Define output path
            output_file_path = self.output_path / "hpmpwp-cpm.csv"
            
            # Create processor with both required arguments
            processor = CPMEventProcessor(
                base_data_path=str(self.input_path),
                output_file_path=str(output_file_path)
            )
            
            result = processor.process_all_events()
            
            if result is not None:
                self.log_step("HPMPWP CPM Processing", "SUCCESS")
                return True
            else:
                self.log_step("HPMPWP CPM Processing", "FAILED", "Process returned None")
                return False
        except Exception as e:
            self.log_step("HPMPWP CPM Processing", "FAILED", error=e)
            return False

    def run_sheet_formatter_pipeline(self) -> bool:
        """Step 10: Run the final sheet formatter pipeline"""
        self.log_step("Sheet Formatter Pipeline", "RUNNING")
        try:
            config = {
                'input_folder': str(self.output_path),
                'master_file': self.master_data_url,
                'output_folder': str(self.processed_path),
                'property_sheet_name': "Sheet1"
            }
            pipeline = CSVProcessorPipeline(**config)
            success = pipeline.process()
            
            if not success:
                self.log_step("Sheet Formatter Pipeline", "FAILED", "Property mapping failed")
                return False
                
            bu_master_url = "https://docs.google.com/spreadsheets/d/14JDO56zkEqtmr2WsaEYuQQfztq8jgMWcGZR9Hkqzci0/edit?gid=30901106"
            bu_config = {
                'input_folder': str(self.processed_path),
                'master_file': bu_master_url,
                'output_folder': str(self.processed_path),
                'bu_sheet_name': "BU Mapping",
                'service_account_file': str(self.service_account_file) #newly added
            }
            bu_pipeline = BUProcessorPipeline(**bu_config)
            bu_success = bu_pipeline.process()
            
            if bu_success:
                self.log_step("Sheet Formatter Pipeline", "SUCCESS", 
                             "Property and BU mapping completed successfully")
                return True
            else:
                self.log_step("Sheet Formatter Pipeline", "FAILED", "BU mapping failed")
                return False
                
        except Exception as e:
            self.log_step("Sheet Formatter Pipeline", "FAILED", error=e)
            return False

    def run_validation(self) -> bool:
        """Step 11: Validate the final processed sheets and generate revenue summary"""
        self.log_step("Validation", "RUNNING", f"Validating sheets in: {self.processed_path}")
        try:
            pd.set_option("display.float_format", lambda x: "%.0f" % x)
            validation_df = validate_processed_sheets(str(self.processed_path))
            
            # Save validation summary to file
            validation_output = self.processed_path / "validation_summary.csv"
            validation_df.to_csv(validation_output, index=False)
            
            self._print_validation_summary(validation_df)
            
            print(f"✅ Validation summary saved to: {validation_output}")
            
            self.log_step("Validation", "SUCCESS", 
                        f"Validation completed. Summary saved to {validation_output}")
            
            # Return False if there are critical errors
            critical_errors = validation_df[
                validation_df['status'].str.contains('Missing price_type|Error processing', 
                                                    case=False, 
                                                    na=False)
            ]
            if not critical_errors.empty:
                self.log_step("Validation", "WARNING", 
                            f"Found {len(critical_errors)} files with critical errors")
                return False
            
            return True
            
        except Exception as e:
            self.log_step("Validation", "FAILED", error=e)
            traceback.print_exc()
            return False

    def _print_validation_summary(self, validation_df: pd.DataFrame):
        """Print detailed validation summary"""
        print("\n" + "=" * 60)
        print("📊 VALIDATION SUMMARY")
        print("=" * 60)
        print(validation_df.to_string(index=False))
        print("=" * 60)
        
        # Check for any errors or issues
        error_rows = validation_df[validation_df['status'] != 'OK']
        if not error_rows.empty:
            print("\n⚠️  VALIDATION WARNINGS/ERRORS DETECTED:")
            print("-" * 60)
            for _, row in error_rows.iterrows():
                print(f"  File: {row['file']}")
                print(f"  Price Type: {row['price_type']}")
                print(f"  Status: {row['status']}")
                print("-" * 60)
        
        # Calculate and display totals
        self._print_grand_totals(validation_df)

    def _print_grand_totals(self, validation_df: pd.DataFrame):
        """Print grand totals from validation"""
        print("\n📈 GRAND TOTALS:")
        print("-" * 60)
        
        def extract_numeric(value):
            if pd.isna(value) or value is None:
                return 0
            if isinstance(value, (int, float)):
                return float(value)
            if isinstance(value, str):
                try:
                    # Extract number before parenthesis
                    return float(value.split('(')[0].strip())
                except (ValueError, AttributeError):
                    return 0
            return 0
        
        ok_rows = validation_df[validation_df['status'] == 'OK'].copy()
        
        if not ok_rows.empty:
            for price_type in ['CPM', 'CPD', 'CPC']:
                price_type_rows = ok_rows[ok_rows['price_type'] == price_type]
                if not price_type_rows.empty:
                    if price_type in ['CPM', 'CPD']:
                        total_imps = price_type_rows['total_impressions'].apply(extract_numeric).sum()
                        print(f"  {price_type} Total Impressions: {int(total_imps):,} ({total_imps/1_000_000:.2f}M)")
                    
                    total_rev = price_type_rows['total_revenue'].apply(extract_numeric).sum()
                    print(f"  {price_type} Total Revenue: ₹{int(total_rev):,} ({total_rev/10_000_000:.2f}Cr)")
            
            print("\n  " + "─" * 56)
            all_imps = ok_rows['total_impressions'].apply(extract_numeric).sum()
            all_rev = ok_rows['total_revenue'].apply(extract_numeric).sum()
            print(f"  OVERALL Total Impressions: {int(all_imps):,} ({all_imps/1_000_000:.2f}M)")
            print(f"  OVERALL Total Revenue: ₹{int(all_rev):,} ({all_rev/10_000_000:.2f}Cr)")
        
        print("=" * 60)

    def check_critical_outputs(self, selected_steps: List[str]) -> List[str]:
        """Check if critical output files exist based on selected steps"""
        missing_critical_outputs = []
        
        if 'beauty' in selected_steps:
            beauty_output = self.output_path / "beauty.csv"
            if not beauty_output.exists():
                missing_critical_outputs.append(f"Beauty output: {beauty_output}")
        
        if 'hpmpwp_cpd' in selected_steps:
            hpmpwp_output = self.output_path / "hpmpwp-cpd.csv"
            if not hpmpwp_output.exists():
                missing_critical_outputs.append(f"HPMPWP CPD output: {hpmpwp_output}")
        
        return missing_critical_outputs

    def run_full_pipeline(self, selected_steps: Optional[List[str]] = None) -> bool:
        """Run the complete data processing pipeline with proper cleanup"""
        print("🚀 Starting Data Processing Pipeline")
        print("=" * 60)
        
        # CRITICAL: Clean directories before running
        if not self.cleanup_directories():
            print("❌ Pipeline aborted due to cleanup failure")
            return False
        
        if not self.check_dependencies():
            print("❌ Pipeline aborted due to missing dependencies")
            return False

        # Determine which steps to run
        if selected_steps is None:
            selected_steps = list(self.AVAILABLE_PROCESSING_STEPS.keys())
            self.log_step("Configuration", "INFO", "Running in FULL mode")
        else:
            self.log_step("Configuration", "INFO", 
                         f"Running in SELECTIVE mode: {', '.join(selected_steps)}")
        
        processing_steps = []
        for step_key in selected_steps:
            if step_key in self.AVAILABLE_PROCESSING_STEPS:
                step_name, step_function = self.AVAILABLE_PROCESSING_STEPS[step_key]
                processing_steps.append((step_name, step_function))
            else:
                self.log_step("Configuration", "WARNING", f"Unknown step key: {step_key}")

        # Build pipeline with mandatory steps
        pipeline_steps = [
            ("Extract Data", lambda: self.run_extract_data(selected_steps)),
            ("Calendar Processing", self.run_calendar_processing)
        ]
        pipeline_steps.extend(processing_steps)
        pipeline_steps.extend([
            ("Sheet Formatter Pipeline", self.run_sheet_formatter_pipeline),
            ("Validation", self.run_validation)
        ])

        selected_step_names = [step[0] for step in pipeline_steps]
        self.log_step("Pipeline Configuration", "SUCCESS", 
                      f"Will execute {len(pipeline_steps)} steps: {', '.join(selected_step_names)}")

        failed_steps = []
        successful_steps = []
        critical_failed = []

        # Execute processing steps with progress tracking
        total_steps = len(pipeline_steps) - 2  # Exclude final 2 steps initially
        for idx, (step_name, step_function) in enumerate(pipeline_steps[:-2], 1):
            try:
                self.log_step("Progress", "INFO", f"Step {idx}/{total_steps}: {step_name}")
                
                if step_function():
                    successful_steps.append(step_name)
                else:
                    failed_steps.append(step_name)
                    
                    # Check if it's a critical step
                    step_key = self._get_step_key_by_name(step_name)
                    if step_key and step_key in self.CRITICAL_STEPS:
                        critical_failed.append(step_name)
            except Exception as e:
                self.log_step(step_name, "FAILED", error=e)
                traceback.print_exc()
                failed_steps.append(step_name)
                
                # Check if it's a critical step
                step_key = self._get_step_key_by_name(step_name)
                if step_key and step_key in self.CRITICAL_STEPS:
                    critical_failed.append(step_name)

        # Check if critical steps failed
        if critical_failed:
            self.log_step("Critical Step Validation", "FAILED", 
                          f"Critical steps failed: {', '.join(critical_failed)}. Aborting final processing.")
            print("\n" + "❌" * 30)
            print("🚫 CRITICAL STEPS FAILED - PIPELINE HALTED")
            print("❌" * 30)
            print(f"The following critical steps failed: {', '.join(critical_failed)}")
            print("Final processing will be skipped.")
            print("Please fix the critical step failures before generating the final report.")
            print("❌" * 30)
            
            # Cleanup partial outputs
            self.cleanup_partial_outputs()
            self.print_pipeline_summary(successful_steps, failed_steps, critical_failed)
            return False

        # Validate critical outputs exist
        selected_critical_steps = [step for step in selected_steps if step in self.CRITICAL_STEPS]
        missing_outputs = self.check_critical_outputs(selected_critical_steps)
        if missing_outputs:
            self.log_step("Output Validation", "FAILED", 
                          f"Critical output files missing: {', '.join(missing_outputs)}")
            print("\n" + "❌" * 30)
            print("🚫 CRITICAL OUTPUT FILES MISSING")
            print("❌" * 30)
            for output in missing_outputs:
                print(f"  └─ {output}")
            print("Final processing will be skipped.")
            print("❌" * 30)
            
            self.cleanup_partial_outputs()
            self.print_pipeline_summary(successful_steps, failed_steps, critical_failed)
            return False

        self.log_step("Critical Step Validation", "SUCCESS", 
                      "All critical steps completed successfully. Proceeding with final processing.")
        
        # Execute final steps
        for idx, (step_name, step_function) in enumerate(pipeline_steps[-2:], total_steps + 1):
            try:
                self.log_step("Progress", "INFO", f"Step {idx}/{total_steps + 2}: {step_name}")
                
                if step_function():
                    successful_steps.append(step_name)
                else:
                    failed_steps.append(step_name)
            except Exception as e:
                self.log_step(step_name, "FAILED", error=e)
                traceback.print_exc()
                failed_steps.append(step_name)

        self.print_pipeline_summary(successful_steps, failed_steps, critical_failed)
        return len(failed_steps) == 0

    def _get_step_key_by_name(self, step_name: str) -> Optional[str]:
        """Get step key from step name"""
        for key, (name, _) in self.AVAILABLE_PROCESSING_STEPS.items():
            if name == step_name:
                return key
        return None

    def run_specific_step(self, step_name: str) -> bool:
        """Run a specific pipeline step"""
        step_map = {
            'extract': self.run_extract_data, 
            'calendar': self.run_calendar_processing,
            'plasdb': self.run_plasdb_processing, 
            'pla': self.run_plasdb_processing,  
            'beauty': self.run_beauty_processing,
            'category': self.run_category_processing, 
            'fixed_property': self.run_fixed_property_processing,
            'hp_targeting': self.run_hp_targeting_processing, 
            'hpmpwp_cpd': self.run_hpmpwp_cpd_processing,
            'hpmpwp_cpm': self.run_hpmpwp_cpm_processing, 
            'sheet_formatter': self.run_sheet_formatter_pipeline,
            'validate': self.run_validation
        }
        
        step_name_lower = step_name.lower()
        if step_name_lower in step_map:
            print(f"🎯 Running specific step: {step_name}")
            return step_map[step_name_lower]()
        else:
            print(f"❌ Unknown step: {step_name}")
            print(f"Available steps: {', '.join(sorted(step_map.keys()))}")
            return False

    def get_available_processing_steps(self) -> Dict[str, str]:
        """Return dictionary of available processing steps for UI"""
        return {key: name for key, (name, _) in self.AVAILABLE_PROCESSING_STEPS.items()}

    def print_pipeline_summary(self, successful_steps: List[str], 
                              failed_steps: List[str], 
                              critical_failed: Optional[List[str]] = None):
        """Print pipeline execution summary"""
        duration = datetime.now() - self.start_time
        print("\n" + "=" * 60)
        print("🎯 PIPELINE EXECUTION SUMMARY")
        print("=" * 60)
        print(f"⏱️  Total Execution Time: {duration}")
        print(f"✅ Successful Steps: {len(successful_steps)}")
        print(f"❌ Failed Steps: {len(failed_steps)}")
        
        if critical_failed:
            print(f"🚫 Critical Steps Failed: {len(critical_failed)}")
        
        if successful_steps:
            print("\n✅ SUCCESSFUL STEPS:")
            for step in successful_steps:
                print(f"  └─ {step}")
        
        if failed_steps:
            print("\n❌ FAILED STEPS:")
            for step in failed_steps:
                is_critical = step in (critical_failed or [])
                critical_marker = " (CRITICAL)" if is_critical else ""
                print(f"  └─ {step}{critical_marker}")

        if not failed_steps:
            print("\n🎉 All pipeline steps completed successfully!")
        elif critical_failed:
            print("\n⚠️  Critical steps must succeed for final report generation!")
        else:
            print(f"\n⚠️  {len(failed_steps)} step(s) failed, but no critical steps were affected.")
        
        print("=" * 60)

    def save_execution_log(self):
        """Save execution log to file"""
        try:
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            log_file = self.base_path / f"pipeline_log_{timestamp}.txt"
            
            with open(log_file, 'w') as f:
                f.write("Data Processing Pipeline Execution Log\n")
                f.write("=" * 50 + "\n")
                f.write(f"Started: {self.start_time}\n")
                f.write(f"Completed: {datetime.now()}\n\n")
                f.write(f"Critical Steps: {', '.join(self.CRITICAL_STEPS.values())}\n\n")
                
                for log_entry in self.execution_log:
                    f.write(f"[{log_entry['timestamp']}] {log_entry['step']}: {log_entry['status']}\n")
                    if log_entry['message']:
                        f.write(f"  Message: {log_entry['message']}\n")
                    if log_entry['error']:
                        f.write(f"  Error: {log_entry['error']}\n")
                    f.write("\n")
            
            print(f"📝 Execution log saved to: {log_file}")
        except Exception as e:
            print(f"⚠️ Could not save execution log: {e}")


def clean_data_folders(*paths_to_clean):
    """
    Safely removes all contents of the specified directories and recreates them.
    
    Args:
        *paths_to_clean: Variable number of paths (str or Path) to clean
    """
    print("🧹 Preparing for a fresh run by cleaning data directories...")
    for path in paths_to_clean:
        path = Path(path)  # Convert to Path object
        
        if path.exists():
            try:
                shutil.rmtree(path)
                print(f"  🗑️  Successfully removed: {path}")
            except OSError as e:
                print(f"  ❌ Error removing directory {path}: {e}")
        else:
            print(f"  ℹ️  Directory not found, skipping: {path}")
        
        try:
            path.mkdir(parents=True, exist_ok=True)
            print(f"  ✅ Recreated directory: {path}")
        except OSError as e:
            print(f"  ❌ Error creating directory {path}: {e}")
    print("-" * 60)


def print_help():
    """Print help information"""
    print("=" * 70)
    print("DATA PROCESSING PIPELINE CONTROLLER")
    print("=" * 70)
    print("\nUsage:")
    print("  python main.py               # Run full pipeline")
    print("  python main.py <step_name>   # Run specific step")
    print("  python main.py selective     # Run with step selection")
    print("  python main.py help          # Show this help message")
    print("\nAvailable steps for specific run:")
    print("  extract, calendar, plasdb, pla, beauty, category,")
    print("  fixed_property, hp_targeting, hpmpwp_cpd, hpmpwp_cpm,")
    print("  sheet_formatter, validate")
    print("\nProcessing steps for selective mode:")
    controller = DataPipelineController()
    for key, name in controller.get_available_processing_steps().items():
        critical_marker = " (CRITICAL)" if key in controller.CRITICAL_STEPS else ""
        print(f"  {key}: {name}{critical_marker}")
    print("\nCritical Steps:")
    print("  These steps must succeed for final report generation:")
    for key, name in controller.CRITICAL_STEPS.items():
        print(f"  - {name}")
    print("\nEnvironment Variables:")
    print("  GOOGLE_SERVICE_ACCOUNT_KEY: Path to service account JSON file")
    print("\nConfiguration:")
    print(f"  Service Account: {controller.service_account_file}")
    print(f"  Base Path: {controller.base_path}")
    print(f"  Input Path: {controller.input_path}")
    print(f"  Output Path: {controller.output_path}")
    print(f"  Processed Path: {controller.processed_path}")
    print("=" * 70)


def main():
    """Main entry point"""
    controller = DataPipelineController()

    # Handle command line arguments
    if len(sys.argv) > 1:
        command = sys.argv[1].lower()
        
        if command == 'help':
            print_help()
            return

        elif command == 'selective':
            # Only clean input_path for selective mode
            clean_data_folders(controller.input_path)
            
            print("\n" + "=" * 60)
            print("SELECTIVE PROCESSING MODE")
            print("=" * 60)
            print("\nAvailable processing steps:")
            steps = controller.get_available_processing_steps()
            
            for i, (key, name) in enumerate(steps.items(), 1):
                critical_marker = " (CRITICAL)" if key in controller.CRITICAL_STEPS else ""
                print(f"  {i}. {name} ({key}){critical_marker}")
            
            print(f"\nℹ️  Critical steps ({', '.join(controller.CRITICAL_STEPS.keys())}) "
                  "must succeed for final report generation.")
            print("\nEnter step numbers separated by commas (e.g., 1,3,5)")
            print("Or enter 'all' for all steps:")
            
            try:
                user_input = input(">>> ").strip().lower()
                
                if user_input == 'all':
                    selected_steps = None
                else:
                    indices = [int(x.strip()) - 1 for x in user_input.split(',')]
                    step_keys = list(steps.keys())
                    selected_steps = [step_keys[i] for i in indices if 0 <= i < len(step_keys)]
                    
                    if not selected_steps:
                        print("❌ No valid steps selected")
                        sys.exit(1)
                    
                    print(f"\nSelected steps: {[steps[key] for key in selected_steps]}")
                
                success = controller.run_full_pipeline(selected_steps)
                sys.exit(0 if success else 1)
                
            except (ValueError, IndexError):
                print("❌ Invalid input format")
                sys.exit(1)
            except KeyboardInterrupt:
                print("\n\n⚠️ Operation cancelled by user")
                sys.exit(1)
        
        else:
            # Run specific step (no cleanup of input_path)
            step_name = sys.argv[1]
            success = controller.run_specific_step(step_name)
            sys.exit(0 if success else 1)
    else:
        # Full pipeline run - clean input_path
        clean_data_folders(controller.input_path)
        success = controller.run_full_pipeline()
        sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
