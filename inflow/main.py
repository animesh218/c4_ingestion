import os
import sys
import traceback
from datetime import datetime
import subprocess
import pandas as pd

# Add current directory to path to ensure imports work
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# Import all your processing modules
try:
    from ml_files.extract_data import (
        smart_clean_all_csv_files,
        validate_date_conversions,
        process_single_sheet,
        process_all_csv_files
    )
    from ml_files.beauty import BeautyReportGenerator
    from ml_files.category import process_input_to_output
    from ml_files.fixed_property import transform_input_data_to_csv
    from ml_files.hp_targeting import HPTargetingProcessor
    from ml_files.hpmpwpopcpd import DynamicRateCardParser, ImprovedCSVProcessor
    from ml_files.hpmpwpopcpm import CPMEventProcessor
    from ml_files.format.sheet_formatter import CSVProcessorPipeline
    from ml_files.format.calendar_format import find_csv_files, process_event_data
    from ml_files.pla import process_data_with_csv_file
    from ml_files.revenue_checker import validate_processed_sheets

except ImportError as e:
    print(f"⚠️ Import warning: {e}")
    print("Some modules may not be available. Please check your file names and imports.")


class DataPipelineController:
    """Controls the execution of the entire data processing pipeline"""

    # MODIFIED: __init__ now accepts URLs as arguments
    def __init__(self, sheet_url=None, master_data_url=None):
        self.base_path = r"C:\voiro-f\impstad\data"
        self.input_path = os.path.join(self.base_path, "extract_data", "formatted")
        self.output_path = os.path.join(self.base_path, "output")
        self.processed_path = os.path.join(self.base_path, "processed")

        # Ensure output directories exist
        os.makedirs(self.output_path, exist_ok=True)
        os.makedirs(self.processed_path, exist_ok=True)
       
        # MODIFIED: Store URLs from arguments, with fallbacks to the original hardcoded values
        self.sheet_url = sheet_url or ""
        self.master_data_url = master_data_url or "https://docs.google.com/spreadsheets/d/14JDO56zkEqtmr2WsaEYuQQfztq8jgMWcGZR9Hkqzci0/edit?gid=0#gid=0"

        # Pipeline execution log
        self.execution_log = []
        self.start_time = datetime.now()

        # Define available processing steps - MODIFIED: Added hp_targeting and fixed_property
        self.AVAILABLE_PROCESSING_STEPS = {
            'pla': ('PLA Processing', self.run_plasdb_processing),
            'beauty': ('Beauty Processing', self.run_beauty_processing),
            'category': ('Category Processing', self.run_category_processing),
            'fixed_property': ('Fixed Property Processing', self.run_fixed_property_processing),
            'hp_targeting': ('HP Targeting Processing', self.run_hp_targeting_processing),
            'hpmpwp_cpd': ('HPMPWP CPD Processing', self.run_hpmpwp_cpd_processing),
            'hpmpwp_cpm': ('HPMPWP CPM Processing', self.run_hpmpwp_cpm_processing)
        }

        # These steps always run regardless of selection
        self.MANDATORY_STEPS = [
            ("Extract Data", self.run_extract_data),
            ("Calendar Processing", self.run_calendar_processing),
            ("Sheet Formatter Pipeline", self.run_sheet_formatter_pipeline),
            ("Validation", self.run_validation)
        ]

    def log_step(self, step_name, status, message="", error=None):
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
        status_icon = "✅" if status == "SUCCESS" else "❌" if status == "FAILED" else "⏳"
        print(f"{status_icon} [{timestamp}] {step_name}: {status}")
        if message:
            print(f"  └─ {message}")
        if error:
            print(f"  └─ ERROR: {error}")

    def check_dependencies(self):
        """Check if required files and directories exist"""
        self.log_step("Dependency Check", "RUNNING")
        required_paths = [self.input_path, self.output_path]
        missing_paths = [path for path in required_paths if not os.path.exists(path)]

        if missing_paths:
            self.log_step("Dependency Check", "FAILED", f"Missing paths: {missing_paths}")
            return False

        self.log_step("Dependency Check", "SUCCESS", "All required directories found")
        return True

    def run_extract_data(self):
        """Step 1: Extract data from Google Sheets, clean, and validate CSV files."""
        self.log_step("Extract Data", "RUNNING", "Fetching data from Google Sheets and cleaning files...")
        try:
            # MODIFIED: Use the URLs passed during initialization
            sheet_urls = [self.sheet_url, self.master_data_url]
            # Filter out any None or empty string URLs
            sheet_urls = [url for url in sheet_urls if url]

            sheets_to_extract = [
                "calendar", "beauty", "fixed_property", "plasdb", "hp_targeting",
                "category", "hpmpwp", "ratecard", "allocation", "target_*", "property"
            ]

            all_extracted_files = []
            for i, sheet_url in enumerate(sheet_urls, 1):
                self.log_step("Extract Data", "RUNNING", f"Processing Sheet {i}/{len(sheet_urls)} from URL: {sheet_url}")
                extracted_files = process_single_sheet(sheet_url, self.input_path, sheets_to_extract)
                all_extracted_files.extend(extracted_files)

            if not all_extracted_files:
                self.log_step("Extract Data", "FAILED", "No files were extracted from Google Sheets.")
                return False

            self.log_step("Extract Data", "RUNNING", "Standardizing date formats...")
            process_all_csv_files(self.input_path)
            self.log_step("Extract Data", "RUNNING", "Smart cleaning all CSV files...")
            smart_clean_all_csv_files(self.input_path)
            self.log_step("Extract Data", "RUNNING", "Validating date conversions...")
            validate_date_conversions(self.input_path)
            self.log_step("Extract Data", "SUCCESS", "Google Sheet extraction, cleaning, and validation completed.")
            return True
        except Exception as e:
            self.log_step("Extract Data", "FAILED", error=e, message="An error occurred during data extraction.")
            traceback.print_exc()
            return False

    def run_calendar_processing(self):
        """Step 2: Process calendar event data and update file"""
        self.log_step("Calendar Processing", "RUNNING")
        try:
            csv_file = os.path.join(self.input_path, "calendar.csv")
            if not os.path.exists(csv_file):
                self.log_step("Calendar Processing", "FAILED", f"File not found: {csv_file}")
                return False
            self.log_step("Calendar Processing", "RUNNING", f"Processing file: {csv_file}")
            processed_df = process_event_data(csv_file, verbose=True)
            processed_df.to_csv(csv_file, index=False)
            self.log_step("Calendar Processing", "SUCCESS", "Calendar data processed and saved.")
            return True
        except Exception as e:
            self.log_step("Calendar Processing", "FAILED", error=e, message="Error during calendar processing.")
            return False

    def run_plasdb_processing(self):
        """Step 3: Process plasdb data using the WorkflowManager"""
        self.log_step("PLA Processing", "RUNNING")
        try:
            main_data_file = os.path.join(self.input_path, "plasdb.csv")
            events_file = os.path.join(self.input_path, "calendar.csv")
            if not os.path.exists(main_data_file) or not os.path.exists(events_file):
                self.log_step("PLA Processing", "FAILED", "Required input files not found.")
                return False
            success = process_data_with_csv_file(main_data_file, events_file)
            if success:
                self.log_step("PLA Processing", "SUCCESS", "PLA data processed successfully.")
                return True
            else:
                self.log_step("PLA Processing", "FAILED", "The processing function returned a failure status.")
                return False
        except Exception as e:
            self.log_step("PLA Processing", "FAILED", error=e, message="An error occurred during PLA processing.")
            return False

    def run_beauty_processing(self):
        """Step 4: Process beauty data"""
        self.log_step("Beauty Processing", "RUNNING")
        try:
            generator = BeautyReportGenerator()
            generator.generate_beauty_report()
            self.log_step("Beauty Processing", "SUCCESS")
            return True
        except Exception as e:
            self.log_step("Beauty Processing", "FAILED", error=e)
            return False

    def run_category_processing(self):
        """Step 5: Process category data"""
        self.log_step("Category Processing", "RUNNING")
        try:
            result_df = process_input_to_output(
                input_file_path="category.csv",
                output_file_path=os.path.join(self.output_path, "category.csv"),
                mapping_file_path="property.csv",
                folder_dir=self.input_path
            )
            if not result_df.empty:
                self.log_step("Category Processing", "SUCCESS", f"Processed {len(result_df)} rows")
                return True
            else:
                self.log_step("Category Processing", "FAILED", "No output generated")
                return False
        except Exception as e:
            self.log_step("Category Processing", "FAILED", error=e)
            return False

    def run_fixed_property_processing(self):
        """Step 6: Process fixed property data"""
        self.log_step("Fixed Property Processing", "RUNNING")
        try:
            input_filename = os.path.join(self.input_path, "fixed_property.csv")
            calendar_filename = os.path.join(self.input_path, "calendar.csv")
            if not os.path.exists(input_filename):
                self.log_step("Fixed Property Processing", "FAILED", f"Input file not found: {input_filename}")
                return False
            if not os.path.exists(calendar_filename):
                self.log_step("Fixed Property Processing", "FAILED", f"Calendar file not found: {calendar_filename}")
                return False
            df, csv_file = transform_input_data_to_csv(input_filename, calendar_filename)
            self.log_step("Fixed Property Processing", "SUCCESS", f"Output saved to: {csv_file}")
            return True
        except Exception as e:
            self.log_step("Fixed Property Processing", "FAILED", error=e)
            return False

    def run_hp_targeting_processing(self):
        """Step 7: Process HP targeting data"""
        self.log_step("HP Targeting Processing", "RUNNING")
        try:
            processor = HPTargetingProcessor(self.input_path, self.output_path)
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

    def run_hpmpwp_cpd_processing(self):
        """Step 8: Process HPMPWP CPD data"""
        self.log_step("HPMPWP CPD Processing", "RUNNING")
        try:
            processor = ImprovedCSVProcessor()
            allocation_file = os.path.join(self.input_path, "allocation.csv")
            imps_plan_file = os.path.join(self.input_path, "hpmpwp.csv")
            rate_card_file = os.path.join(self.input_path, "ratecard.csv")
            calendar_file = os.path.join(self.input_path, "calendar.csv")
            output_file = os.path.join(self.output_path, "hpmpwp-cpd.csv")
            if not processor.load_data(allocation_file, imps_plan_file, rate_card_file, calendar_file):
                self.log_step("HPMPWP CPD Processing", "FAILED", "Failed to load data")
                return False
            processor.generate_output()
            processor.save_output(output_file)
            self.log_step("HPMPWP CPD Processing", "SUCCESS")
            return True
        except Exception as e:
            self.log_step("HPMPWP CPD Processing", "FAILED", error=e)
            return False

    def run_hpmpwp_cpm_processing(self):
        """Step 9: Process HPMPWP CPM data"""
        self.log_step("HPMPWP CPM Processing", "RUNNING")
        try:
            processor = CPMEventProcessor(self.input_path)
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

    def run_sheet_formatter_pipeline(self):
        """Step 10: Run the final sheet formatter pipeline"""
        self.log_step("Sheet Formatter Pipeline", "RUNNING")
        try:
            config = {
                'input_folder': self.output_path,
                # MODIFIED: Use the master_data_url passed during initialization
                'master_file': self.master_data_url,
                'output_folder': self.processed_path,
                'property_sheet_name': "Sheet1"
            }
            pipeline = CSVProcessorPipeline(**config)
            success = pipeline.process()
            if success:
                self.log_step("Sheet Formatter Pipeline", "SUCCESS", "CSVProcessorPipeline completed successfully")
                return True
            else:
                self.log_step("Sheet Formatter Pipeline", "FAILED", "CSVProcessorPipeline returned False")
                return False
        except Exception as e:
            self.log_step("Sheet Formatter Pipeline", "FAILED", error=e)
            return False

    def run_validation(self):
        """Step 11: Validate the final processed sheets"""
        self.log_step("Validation", "RUNNING", f"Validating sheets in: {self.processed_path}")
        try:
            folder = self.processed_path
            pd.set_option("display.float_format", lambda x: "%.0f" % x)
            validation_df = validate_processed_sheets(folder)
           
            print("\n--- Validation Summary ---")
            print(validation_df)
            print("------------------------\n")

            output_file = os.path.join(self.output_path, "validation_summary.csv")
            validation_df.to_csv(output_file, index=False)
            self.log_step("Validation", "SUCCESS", f"Validation summary saved to {output_file}")
            return True
        except NameError:
            self.log_step("Validation", "FAILED", error="The function 'validate_processed_sheets' is not defined or imported.")
            traceback.print_exc()
            return False
        except Exception as e:
            self.log_step("Validation", "FAILED", error=e)
            traceback.print_exc()
            return False

    def run_full_pipeline(self, selected_steps=None):
        """Run the complete data processing pipeline"""
        print("🚀 Starting Data Processing Pipeline")
        print("=" * 60)
        if not self.check_dependencies():
            print("❌ Pipeline aborted due to missing dependencies")
            return False

        pipeline_steps = list(self.MANDATORY_STEPS)
       
        if selected_steps is None:
            for step_key, (step_name, step_function) in self.AVAILABLE_PROCESSING_STEPS.items():
                pipeline_steps.insert(-2, (step_name, step_function))
        else:
            for step_key in selected_steps:
                if step_key in self.AVAILABLE_PROCESSING_STEPS:
                    step_name, step_function = self.AVAILABLE_PROCESSING_STEPS[step_key]
                    pipeline_steps.insert(-2, (step_name, step_function))
                else:
                    self.log_step("Configuration", "WARNING", f"Unknown step key: {step_key}")

        selected_step_names = [step[0] for step in pipeline_steps]
        self.log_step("Pipeline Configuration", "SUCCESS", f"Will execute {len(pipeline_steps)} steps: {', '.join(selected_step_names)}")

        failed_steps = []
        successful_steps = []
        for step_name, step_function in pipeline_steps:
            try:
                if step_function():
                    successful_steps.append(step_name)
                else:
                    failed_steps.append(step_name)
            except Exception as e:
                self.log_step(step_name, "FAILED", error=e)
                failed_steps.append(step_name)

        self.print_pipeline_summary(successful_steps, failed_steps)
        return len(failed_steps) == 0

    def run_specific_step(self, step_name):
        """Run a specific pipeline step"""
        step_map = {
            'extract': self.run_extract_data, 
            'calendar': self.run_calendar_processing,
            'plasdb': self.run_plasdb_processing, 
            'beauty': self.run_beauty_processing,
            'category': self.run_category_processing, 
            'fixed_property': self.run_fixed_property_processing,
            'hp_targeting': self.run_hp_targeting_processing, 
            'hpmpwp_cpd': self.run_hpmpwp_cpd_processing,
            'hpmpwp_cpm': self.run_hpmpwp_cpm_processing, 
            'sheet_formatter': self.run_sheet_formatter_pipeline,
            'validate': self.run_validation
        }
        if step_name.lower() in step_map:
            print(f"🎯 Running specific step: {step_name}")
            return step_map[step_name.lower()]()
        else:
            print(f"❌ Unknown step: {step_name}")
            print(f"Available steps: {', '.join(step_map.keys())}")
            return False

    def get_available_processing_steps(self):
        """Return dictionary of available processing steps for UI"""
        return {key: name for key, (name, _) in self.AVAILABLE_PROCESSING_STEPS.items()}

    def print_pipeline_summary(self, successful_steps, failed_steps):
        """Print pipeline execution summary"""
        duration = datetime.now() - self.start_time
        print("\n" + "=" * 60)
        print("🎯 PIPELINE EXECUTION SUMMARY")
        print("=" * 60)
        print(f"⏱️  Total Execution Time: {duration}")
        print(f"✅ Successful Steps: {len(successful_steps)}")
        print(f"❌ Failed Steps: {len(failed_steps)}")
        if successful_steps:
            print("\n✅ SUCCESSFUL STEPS:")
            for step in successful_steps:
                print(f"  └─ {step}")
        if failed_steps:
            print("\n❌ FAILED STEPS:")
            for step in failed_steps:
                print(f"  └─ {step}")
        if not failed_steps:
            print("\n🎉 All pipeline steps completed successfully!")
        else:
            print(f"\n⚠️  {len(failed_steps)} step(s) failed. Check logs above for details.")
        self.save_execution_log()

    def save_execution_log(self):
        """Save execution log to file"""
        try:
            log_file = os.path.join(self.output_path, f"pipeline_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
            with open(log_file, 'w') as f:
                f.write("Data Processing Pipeline Execution Log\n" + "=" * 50 + "\n")
                f.write(f"Started: {self.start_time}\nCompleted: {datetime.now()}\n\n")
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


def main():
    """Main entry point"""
    controller = DataPipelineController()
    if len(sys.argv) > 1:
        if sys.argv[1].lower() == 'help':
            print("Data Processing Pipeline Controller\nUsage:")
            print("  python main.py              # Run full pipeline")
            print("  python main.py <step_name>  # Run specific step")
            print("  python main.py selective    # Run with step selection")
            print("\nAvailable steps for specific run:")
            print("  extract, calendar, plasdb, beauty, category, fixed_property,")
            print("  hp_targeting, hpmpwp_cpd, hpmpwp_cpm, sheet_formatter, validate")
            print("\nAvailable processing steps for selective mode:")
            for key, name in controller.get_available_processing_steps().items():
                print(f"  {key}: {name}")
            return

        elif sys.argv[1].lower() == 'selective':
            print("Available processing steps:")
            steps = controller.get_available_processing_steps()
            for i, (key, name) in enumerate(steps.items(), 1):
                print(f"  {i}. {name} ({key})")
            print("\nEnter step numbers separated by commas (e.g., 1,3,5) or 'all' for all steps:")
            user_input = input().strip().lower()
            if user_input == 'all':
                selected_steps = None
            else:
                try:
                    indices = [int(x.strip()) - 1 for x in user_input.split(',')]
                    step_keys = list(steps.keys())
                    selected_steps = [step_keys[i] for i in indices if 0 <= i < len(step_keys)]
                    if not selected_steps:
                        print("❌ No valid steps selected")
                        return
                    print(f"Selected steps: {[steps[key] for key in selected_steps]}")
                except (ValueError, IndexError):
                    print("❌ Invalid input format")
                    return
            success = controller.run_full_pipeline(selected_steps)
            sys.exit(0 if success else 1)
        else:
            step_name = sys.argv[1]
            success = controller.run_specific_step(step_name)
            sys.exit(0 if success else 1)
    else:
        success = controller.run_full_pipeline()
        sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
