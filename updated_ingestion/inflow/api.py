from flask import Flask, jsonify, request, send_file
import os
import logging
from datetime import datetime
import traceback
import zipfile
import tempfile
import shutil
import pandas as pd

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)

try:
    from main import DataPipelineController
except ImportError as e:
    logger.warning(f"Could not import DataPipelineController: {e}")
    logger.warning("The /api/pipeline/run endpoint will not work without this dependency.")

def clear_directory(directory_path):
    """Clear all files and subdirectories from a directory"""
    if not os.path.exists(directory_path):
        logger.info(f"Directory does not exist, creating: {directory_path}")
        os.makedirs(directory_path, exist_ok=True)
        return
    try:
        for filename in os.listdir(directory_path):
            file_path = os.path.join(directory_path, filename)
            try:
                if os.path.isfile(file_path) or os.path.islink(file_path):
                    os.unlink(file_path)
                elif os.path.isdir(file_path):
                    shutil.rmtree(file_path)
            except Exception as e:
                logger.error(f"Failed to delete {file_path}. Reason: {str(e)}")
                raise
        logger.info(f"Successfully cleared directory: {directory_path}")
    except Exception as e:
        logger.error(f"Error clearing directory {directory_path}: {str(e)}")
        raise

def create_zip_from_directory(source_dir, zip_path):
    """Create a ZIP file from a directory"""
    try:
        with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for root, dirs, files in os.walk(source_dir):
                for file in files:
                    file_path = os.path.join(root, file)
                    archive_name = os.path.relpath(file_path, source_dir)
                    zipf.write(file_path, archive_name)
        logger.info(f"ZIP file created successfully: {zip_path}")
        return zip_path
    except Exception as e:
        logger.error(f"Error creating ZIP: {str(e)}")
        raise

def parse_execution_log(log_entries):
    """Parse execution log entries to ensure consistent format for frontend"""
    parsed_log = []
    if not isinstance(log_entries, list):
        return parsed_log
    for entry in log_entries:
        if isinstance(entry, dict) and 'status' in entry and 'step' in entry:
            parsed_log.append(entry)
    return parsed_log

@app.route('/api/pipeline/available-steps', methods=['GET'])
def get_available_steps():
    """Get available processing steps for selective execution"""
    try:
        pipeline = DataPipelineController()
        available_steps = pipeline.get_available_processing_steps()
        return jsonify({
            'available_steps': available_steps,
            'message': 'Available processing steps retrieved successfully'
        }), 200
    except Exception as e:
        logger.error(f"Error getting available steps: {str(e)}")
        return jsonify({
            'error': f'Failed to get available steps: {str(e)}',
            'traceback': traceback.format_exc()
        }), 500

@app.route('/api/pipeline/run', methods=['POST'])
def run_pipeline():
    """Runs the data pipeline and returns a log summary."""
    try:
        logger.info("=== Pipeline run requested ===")
        request_data = request.get_json() or {}
        logger.info(f"Request data: {request_data}")
        
        selected_steps = request_data.get('selected_steps')
        processing_mode = request_data.get('processing_mode', 'full')
        sheet_url = request_data.get('sheet_url')
        master_data_url = request_data.get('master_data_url')

        logger.info(f"Processing mode: {processing_mode}")
        logger.info(f"Selected steps: {selected_steps}")
        logger.info(f"Received Sheet URL: {sheet_url}")
        logger.info(f"Received Master Data URL: {master_data_url}")

        try:
            pipeline = DataPipelineController(sheet_url=sheet_url, master_data_url=master_data_url)
            logger.info("Pipeline instance created successfully")
        except Exception as e:
            logger.error(f"Failed to create pipeline: {str(e)}")
            return jsonify({
                'error': f'Failed to create pipeline: {str(e)}',
                'traceback': traceback.format_exc(), 'log': []
            }), 500

        # MODIFICATION: Clear all relevant directories before the pipeline runs.
        dirs_to_clear = {
            "Input": pipeline.input_path,
            "Output": pipeline.output_path,
            "Processed": pipeline.processed_path
        }

        try:
            logger.info("Clearing all pipeline directories before execution...")
            for name, path in dirs_to_clear.items():
                logger.info(f"Clearing {name} directory: {path}")
                clear_directory(path)
        except Exception as e:
            logger.error(f"Failed to clear pipeline directories: {str(e)}")
            return jsonify({
                'error': f'Failed to clear directories: {str(e)}',
                'traceback': traceback.format_exc(),
                'log': []
            }), 500

        try:
            logger.info("Starting pipeline execution...")
            if processing_mode == 'selective' and selected_steps:
                success = pipeline.run_full_pipeline(selected_steps)
            else:
                success = pipeline.run_full_pipeline()
            logger.info(f"Pipeline execution completed. Success: {success}")
        except Exception as e:
            logger.error(f"Pipeline execution failed: {str(e)}")
            parsed_log = parse_execution_log(getattr(pipeline, 'execution_log', []))
            return jsonify({
                'error': f'Pipeline execution failed: {str(e)}',
                'traceback': traceback.format_exc(), 'log': parsed_log
            }), 500

        parsed_log = parse_execution_log(getattr(pipeline, 'execution_log', []))
        if not success:
            logger.error("Pipeline returned False")
            return jsonify({'error': 'Pipeline execution failed', 'log': parsed_log}), 500

        return jsonify({
            'message': 'Pipeline completed successfully',
            'log': parsed_log
        }), 200

    except Exception as e:
        logger.error(f"Unexpected error in run_pipeline: {str(e)}", exc_info=True)
        return jsonify({
            'error': f'An unexpected error occurred: {str(e)}',
            'traceback': traceback.format_exc(), 'log': []
        }), 500

@app.route('/api/pipeline/download', methods=['GET'])
def download_files():
    """Downloads the most recently processed files as a ZIP."""
    try:
        pipeline = DataPipelineController()
        processed_dir = pipeline.processed_path
        logger.info(f"Download requested from processed directory: {processed_dir}")

        if not os.path.exists(processed_dir) or not os.listdir(processed_dir):
            logger.error(f"Processed directory is empty or does not exist: {processed_dir}")
            return jsonify({'error': 'Processed directory is empty. Run the pipeline first.'}), 404

        with tempfile.NamedTemporaryFile(delete=False, suffix='.zip') as temp_zip:
            temp_zip_path = temp_zip.name
        
        create_zip_from_directory(processed_dir, temp_zip_path)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_filename = f"processed_files_{timestamp}.zip"
        
        return send_file(
            temp_zip_path,
            as_attachment=True,
            download_name=zip_filename,
            mimetype='application/zip'
        )
    except Exception as e:
        logger.error(f"Failed to create or send ZIP file: {str(e)}", exc_info=True)
        return jsonify({
            'error': f'Failed to create ZIP file: {str(e)}',
            'traceback': traceback.format_exc()
        }), 500

@app.route('/api/test', methods=['GET'])
def test_endpoint():
    """Test endpoint to check if the API is working"""
    try:
        pipeline = DataPipelineController()
        return jsonify({
            'status': 'API is working', 'timestamp': datetime.now().isoformat(),
            'processed_dir': pipeline.processed_path,
            'available_processing_steps': pipeline.get_available_processing_steps()
        }), 200
    except Exception as e:
        return jsonify({
            'status': 'API is working but DataPipelineController import failed',
            'error': str(e), 'traceback': traceback.format_exc()
        }), 500

@app.route('/api/clear-processed', methods=['POST'])
def clear_processed_files():
    """Endpoint to manually clear processed files"""
    try:
        pipeline = DataPipelineController()
        processed_dir = pipeline.processed_path
        logger.info(f"Clearing processed directory: {processed_dir}")
        clear_directory(processed_dir)
        return jsonify({'message': 'Processed directory cleared successfully'}), 200
    except Exception as e:
        logger.error(f"Failed to clear processed directory: {str(e)}", exc_info=True)
        return jsonify({
            'error': f'Failed to clear processed directory: {str(e)}',
            'traceback': traceback.format_exc()
        }), 500

@app.route('/')
def home():
    return send_file('static/index.html')

@app.errorhandler(404)
def not_found(error):
    return jsonify({'error': 'Endpoint not found'}), 404

@app.errorhandler(500)
def internal_error(error):
    logger.error(f"Internal server error: {error}", exc_info=True)
    return jsonify({
        'error': 'Internal server error', 'message': str(error),
        'traceback': traceback.format_exc()
    }), 500

@app.route('/api/validation/summary', methods=['GET'])
def get_validation_summary():
    """Returns the validation summary data as JSON"""
    try:
        pipeline = DataPipelineController()
        validation_file = os.path.join(pipeline.output_path, "validation_summary.csv")

        if not os.path.exists(validation_file):
            logger.warning(f"Validation file not found in {pipeline.output_path}")
            return jsonify({
                'message': 'No validation summary available. Run the pipeline with validation step.',
                'validation_data': []
            }), 404
        
        df = pd.read_csv(validation_file)
        validation_data = df.fillna('').to_dict(orient='records')
        return jsonify({'validation_data': validation_data}), 200
    except Exception as e:
        logger.error(f"Error loading validation summary: {e}", exc_info=True)
        return jsonify({
            'message': 'Error reading validation summary.', 'error': str(e),
            'traceback': traceback.format_exc()
        }), 500

if __name__ == '__main__':
    host = os.environ.get('FLASK_HOST', '0.0.0.0')
    port = int(os.environ.get('FLASK_PORT', 5000))
    debug = os.environ.get('FLASK_DEBUG', 'True').lower() == 'true'
    
    print(f"Starting Flask API server on http://{host}:{port}")
    print(f"Debug mode: {debug}")
    app.run(host=host, port=port, debug=debug)
