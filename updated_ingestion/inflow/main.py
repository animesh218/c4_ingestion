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

    def __init__(self, sheet_url=None, master_data_url=None):
        self.base_path = r"C:\voiro-f\impstad\data"
        self.input_path = os.path.join(self.base_path, "extract_data", "formatted")
        self.output_path = os.path.join(self.base_path, "output")
        self.processed_path = os.path.join(self.base_path, "processed")

        # Ensure output directories exist
        os.makedirs(self.output_path, exist_ok=True)
        os.makedirs(self.processed_path, exist_ok=True)
       
        self.sheet_url = sheet_url or ""
        self.master_data_url = master_data_url or "https://docs.google.com/spreadsheets/d/14JDO56zkEqtmr2WsaEYuQQfztq8jgMWcGZR9Hkqzci0/edit?gid=0#gid=0"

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

    def check_critical_outputs(self, selected_steps):
        """Check if critical output files exist based on selected steps"""
        missing_critical_outputs = []
        
        if 'beauty' in selected_steps:
            # Check for beauty output files (adjust paths as needed)
            beauty_output = os.path.join(self.output_path, "beauty.csv")
            if not os.path.exists(beauty_output):
                missing_critical_outputs.append(f"Beauty output: {beauty_output}")
        
        if 'hpmpwp_cpd' in selected_steps:
            # Check for HPMPWP CPD output files
            hpmpwp_output = os.path.join(self.output_path, "hpmpwp-cpd.csv")
            if not os.path.exists(hpmpwp_output):
                missing_critical_outputs.append(f"HPMPWP CPD output: {hpmpwp_output}")
        
        return missing_critical_outputs

    def validate_step_success(self, step_name):
        """Check if a step completed successfully by looking at the execution log"""
        for log_entry in reversed(self.execution_log):
            if log_entry['step'] == step_name:
                return log_entry['status'] == 'SUCCESS'
        return False

    def run_extract_data(self):
        """Step 1: Extract data from Google Sheets, clean, and validate CSV files."""
        self.log_step("Extract Data", "RUNNING", "Fetching data from Google Sheets and cleaning files...")
        try:
            sheet_urls = [self.sheet_url, self.master_data_url]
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
            
            # Verify the output file was created
            expected_output = os.path.join(self.output_path, "beauty.csv")
            if os.path.exists(expected_output):
                self.log_step("Beauty Processing", "SUCCESS", f"Output file created: {expected_output}")
                return True
            else:
                self.log_step("Beauty Processing", "FAILED", f"Expected output file not found: {expected_output}")
                return False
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
            
            # Verify the output file was created
            if os.path.exists(output_file):
                self.log_step("HPMPWP CPD Processing", "SUCCESS", f"Output file created: {output_file}")
                return True
            else:
                self.log_step("HPMPWP CPD Processing", "FAILED", f"Expected output file not found: {output_file}")
                return False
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

        # Build pipeline steps
        processing_steps = []
        
        if selected_steps is None:
            selected_steps = list(self.AVAILABLE_PROCESSING_STEPS.keys())
        
        # Add selected processing steps
        for step_key in selected_steps:
            if step_key in self.AVAILABLE_PROCESSING_STEPS:
                step_name, step_function = self.AVAILABLE_PROCESSING_STEPS[step_key]
                processing_steps.append((step_name, step_function))
            else:
                self.log_step("Configuration", "WARNING", f"Unknown step key: {step_key}")

        # Build complete pipeline: mandatory steps + processing steps
        pipeline_steps = [
            ("Extract Data", self.run_extract_data),
            ("Calendar Processing", self.run_calendar_processing)
        ]
        pipeline_steps.extend(processing_steps)
        pipeline_steps.extend([
            ("Sheet Formatter Pipeline", self.run_sheet_formatter_pipeline),
            ("Validation", self.run_validation)
        ])

        selected_step_names = [step[0] for step in pipeline_steps]
        self.log_step("Pipeline Configuration", "SUCCESS", f"Will execute {len(pipeline_steps)} steps: {', '.join(selected_step_names)}")

        # Enhanced execution with critical step checking
        failed_steps = []
        successful_steps = []
        critical_failed = []

        # Execute all steps except the last two (Sheet Formatter and Validation)
        for step_name, step_function in pipeline_steps[:-2]:
            try:
                if step_function():
                    successful_steps.append(step_name)
                else:
                    failed_steps.append(step_name)
                    # Check if this is a critical step
                    step_key = None
                    for key, (name, _) in self.AVAILABLE_PROCESSING_STEPS.items():
                        if name == step_name:
                            step_key = key
                            break
                    
                    if step_key and step_key in self.CRITICAL_STEPS:
                        critical_failed.append(step_name)
            except Exception as e:
                self.log_step(step_name, "FAILED", error=e)
                failed_steps.append(step_name)
                # Check if this is a critical step
                step_key = None
                for key, (name, _) in self.AVAILABLE_PROCESSING_STEPS.items():
                    if name == step_name:
                        step_key = key
                        break
                
                if step_key and step_key in self.CRITICAL_STEPS:
                    critical_failed.append(step_name)

        # Check critical steps before proceeding to final steps
        if critical_failed:
            self.log_step("Critical Step Validation", "FAILED", 
                         f"Critical steps failed: {', '.join(critical_failed)}. Aborting final processing steps.")
            print("\n" + "❌" * 60)
            print("🚫 CRITICAL STEPS FAILED - PIPELINE HALTED")
            print("❌" * 60)
            print(f"The following critical steps failed: {', '.join(critical_failed)}")
            print("Final processing (Sheet Formatter Pipeline and Validation) will be skipped.")
            print("Please fix the critical step failures before generating the final report.")
            print("❌" * 60)
            self.print_pipeline_summary(successful_steps, failed_steps, critical_failed)
            return False

        # Verify critical outputs exist
        selected_critical_steps = [step for step in selected_steps if step in self.CRITICAL_STEPS]
        missing_outputs = self.check_critical_outputs(selected_critical_steps)
        if missing_outputs:
            self.log_step("Output Validation", "FAILED", 
                         f"Critical output files missing: {', '.join(missing_outputs)}")
            print("\n" + "❌" * 60)
            print("🚫 CRITICAL OUTPUT FILES MISSING")
            print("❌" * 60)
            for output in missing_outputs:
                print(f"  └─ {output}")
            print("Final processing will be skipped until critical outputs are generated.")
            print("❌" * 60)
            self.print_pipeline_summary(successful_steps, failed_steps, critical_failed)
            return False

        # Execute final steps (Sheet Formatter and Validation) only if critical steps succeeded
        self.log_step("Critical Step Validation", "SUCCESS", "All critical steps completed successfully. Proceeding with final processing.")
        
        for step_name, step_function in pipeline_steps[-2:]:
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

    def print_pipeline_summary(self, successful_steps, failed_steps, critical_failed=None):
        """Print pipeline execution summary"""
        duration = datetime.now() - self.start_time
        print("\n" + "=" * 60)
        print("🎯 PIPELINE EXECUTION SUMMARY")
        print("=" * 60)
        print(f"⏱️  Total Execution Time: {duration}")
        print(f"✅ Successful Steps: {len(successful_steps)}")
        print(f"❌ Failed Steps: {len(failed_steps)}")
        
        # Critical step information
        if critical_failed:
            print(f"🚫 Critical Steps Failed: {len(critical_failed)}")
        
        if successful_steps:
            print("\n✅ SUCCESSFUL STEPS:")
            for step in successful_steps:
                print(f"  └─ {step}")
        if failed_steps:
            print("\n❌ FAILED STEPS:")
            for step in failed_steps:
                is_critical = step in [self.CRITICAL_STEPS.get(key, '') for key in self.CRITICAL_STEPS]
                critical_marker = "" if is_critical else ""
                print(f"  └─ {step}{critical_marker}")
        
        # Critical step specific messaging
        if critical_failed:
            print(f"\n🚫 CRITICAL STEPS THAT FAILED:")
            for step in critical_failed:
                print(f"  └─ {step}")
            print("\n⚠️  Critical steps must succeed for final report generation!")
        elif not failed_steps:
            print("\n🎉 All pipeline steps completed successfully!")
        else:
            print(f"\n⚠️  {len(failed_steps)} step(s) failed, but no critical steps were affected.")
            
        self.save_execution_log()

    def save_execution_log(self):
        """Save execution log to file"""
        try:
            log_file = os.path.join(self.output_path, f"pipeline_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
            with open(log_file, 'w') as f:
                f.write("Data Processing Pipeline Execution Log\n" + "=" * 50 + "\n")
                f.write(f"Started: {self.start_time}\nCompleted: {datetime.now()}\n\n")
                
                # Critical steps information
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
                critical_marker = "" if key in controller.CRITICAL_STEPS else ""
                print(f"  {key}: {name}{critical_marker}")
            return

        elif sys.argv[1].lower() == 'selective':
            print("Available processing steps:")
            steps = controller.get_available_processing_steps()
            for i, (key, name) in enumerate(steps.items(), 1):
                critical_marker = "" if key in controller.CRITICAL_STEPS else ""
                print(f"  {i}. {name} ({key}){critical_marker}")
            print(f"\nCritical steps ({', '.join(controller.CRITICAL_STEPS.keys())}) must succeed for final report generation.")
            print("Enter step numbers separated by commas (e.g., 1,3,5) or 'all' for all steps:")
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
