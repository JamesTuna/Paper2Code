from celery import Celery
from datetime import datetime, timedelta
import os
import base64
import string
import time
from database import SessionLocal, Paper, TaskStatus
from anthropic import Anthropic
from dotenv import load_dotenv
import json
import re
import subprocess
import shutil
from pathlib import Path
import glob
import hashlib
import redis

# Load environment variables
load_dotenv()

celery_app = Celery(
    'tasks',
    broker='redis://localhost:6379/0',
    backend='redis://localhost:6379/0'
)

# Configuration for maximum concurrent processing
MAX_CONCURRENT_PROCESSING = int(os.getenv('MAX_CONCURRENT_PROCESSING', '2'))

# Configuration for fallback logic (disabled by default)
ENABLE_FALLBACK = os.getenv('ENABLE_FALLBACK', 'false').lower() in ('true', '1', 'yes', 'on')

# Redis client for distributed concurrency control
redis_client = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)

def initialize_queue_on_startup():
    """Initialize queue state on startup - sync Redis with database reality"""
    try:
        from database import SessionLocal, Paper, TaskStatus
        
        print("=== Initializing Queue on Startup ===")
        
        db = SessionLocal()
        try:
            # Count actual processing tasks in database
            actual_processing = db.query(Paper).filter(
                Paper.status == TaskStatus.PROCESSING
            ).count()
            
            # Reset Redis counter to match database
            redis_client.set("processing_count", actual_processing)
            
            print(f"✅ Synchronized Redis counter with database: {actual_processing} processing tasks")
            
            # Try to promote any pending tasks
            pending_count = db.query(Paper).filter(
                Paper.status == TaskStatus.PENDING
            ).count()
            
            if pending_count > 0 and actual_processing < MAX_CONCURRENT_PROCESSING:
                print(f"Found {pending_count} pending tasks, promoting...")
                promoted = promote_pending_tasks()
                if promoted:
                    print("✅ Promoted pending task on startup")
                else:
                    print("ℹ️  No tasks promoted (may be at capacity)")
            
            print("=== Queue Initialization Complete ===")
            
        finally:
            db.close()
            
    except Exception as e:
        print(f"⚠️  Warning: Queue initialization failed: {e}")
        print("Queue will operate normally but may need manual sync")

def promote_pending_tasks():
    """Check for pending tasks and promote them to processing when slots are available"""
    try:
        from database import SessionLocal, Paper, TaskStatus
        
        db = SessionLocal()
        try:
            # Check current processing count
            current_count = redis_client.get("processing_count") or 0
            current_count = int(current_count)
            
            if current_count < MAX_CONCURRENT_PROCESSING:
                # Find the oldest pending task
                pending_paper = db.query(Paper).filter(
                    Paper.status == TaskStatus.PENDING
                ).order_by(Paper.upload_time.asc()).first()
                
                if pending_paper:
                    # Try to promote this task
                    new_count = redis_client.incr("processing_count")
                    
                    if new_count <= MAX_CONCURRENT_PROCESSING:
                        # Successfully acquired slot, restart the task
                        pending_paper.status = TaskStatus.PROCESSING
                        db.commit()
                        
                        print(f"Promoting pending task {pending_paper.id} to processing ({new_count}/{MAX_CONCURRENT_PROCESSING})")
                        
                        # Re-queue the task for processing with pre-promotion flag
                        from celery import current_app
                        current_app.send_task(
                            'tasks.process_paper',
                            args=[pending_paper.id, pending_paper.file_path, True],  # True = pre-promoted
                            retry=False
                        )
                        
                        return True
                    else:
                        # Race condition, another task got the slot
                        redis_client.decr("processing_count")
                        
            return False
            
        finally:
            db.close()
            
    except Exception as e:
        print(f"Error promoting pending tasks: {str(e)}")
        return False

celery_app.conf.update(
    task_serializer='json',
    accept_content=['json'],
    result_serializer='json',
    timezone='UTC',
    enable_utc=True,
)

def generate_unique_postfix(paper_filename, paper_id):
    """Generate a unique postfix for identifying generated code"""
    # Create a unique hash from paper filename and ID
    unique_string = f"{paper_filename}_{paper_id}_{datetime.now().isoformat()}"
    hash_object = hashlib.md5(unique_string.encode())
    hash_hex = hash_object.hexdigest()[:8]  # Use first 8 characters
    
    # Add timestamp for readability
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    return f"{hash_hex}_{timestamp}"

def find_generated_folder(working_dir, paper_filename, before_timestamp, postfix=None):
    """Find the folder generated by Claude Code subprocess with strict postfix matching"""
    try:
        # Extract paper name for pattern matching
        paper_base = paper_filename.replace('.pdf', '')
        
        # IMPORTANT: If postfix is provided, ONLY search for folders with that postfix
        # This prevents mapping multiple papers to the same code folder
        if postfix:
            print(f"Searching for folders with postfix: {postfix}")
            
            # Strict postfix patterns - folder name MUST contain the exact postfix
            potential_patterns = [
                f"*_{postfix}",      # Exact postfix match
            ]
            
            print(f"Using strict postfix patterns: {potential_patterns}")
        else:
            print("WARNING: No postfix provided, using fallback patterns (may cause conflicts)")
            # Fallback patterns (only when no postfix available)
            potential_patterns = [
                f"*_{datetime.now().strftime('%Y%m%d')}",
                f"*{datetime.now().strftime('%Y%m%d')}*",
                f"*_{datetime.now().strftime('%Y%m')}*"
            ]
        
        found_folders = []
        
        for pattern in potential_patterns:
            folders = glob.glob(os.path.join(working_dir, pattern))
            for folder in folders:
                if os.path.isdir(folder):
                    folder_name = os.path.basename(folder)
                    
                    # If postfix is provided, ensure STRICT matching
                    if postfix:
                        if postfix not in folder_name:
                            print(f"Skipping folder {folder_name} - does not contain postfix {postfix}")
                            continue
                        else:
                            print(f"Found matching folder: {folder_name} (contains postfix {postfix})")
                    
                    # Check if folder was created after our timestamp
                    folder_stat = os.stat(folder)
                    folder_mtime = datetime.fromtimestamp(folder_stat.st_mtime)
                    
                    # Allow some buffer time (folders created within last 15 minutes)
                    if folder_mtime >= before_timestamp - timedelta(minutes=1):
                        found_folders.append(folder)
                        print(f"Added folder to candidates: {folder_name} (created: {folder_mtime})")
                    else:
                        print(f"Skipping folder {folder_name} - created before timestamp {before_timestamp}")
        
        # If postfix is provided, skip the general folder scan to avoid conflicts
        # Only use general scan as fallback when no postfix is available
        if not postfix:
            print("Performing general folder scan (no postfix available)")
            # Also check for folders without strict date pattern but created recently
            all_folders = [d for d in os.listdir(working_dir) if os.path.isdir(os.path.join(working_dir, d))]
            for folder_name in all_folders:
                folder_path = os.path.join(working_dir, folder_name)
                # Skip hidden folders and known system folders
                if folder_name.startswith('.') or folder_name in ['backend', 'frontend', 'papers', 'storage']:
                    continue
                
                folder_stat = os.stat(folder_path)
                folder_mtime = datetime.fromtimestamp(folder_stat.st_mtime)
                
                if folder_mtime >= before_timestamp - timedelta(minutes=1):
                    if folder_path not in found_folders:
                        found_folders.append(folder_path)
                        print(f"Added folder from general scan: {folder_name}")
        else:
            print("Skipping general folder scan - using strict postfix matching")
        
        if found_folders:
            # Return the most recently created folder
            found_folders.sort(key=lambda x: os.path.getmtime(x), reverse=True)
            selected_folder = found_folders[0]
            print(f"Selected folder: {os.path.basename(selected_folder)} from {len(found_folders)} candidates")
            return selected_folder
        
        if postfix:
            print(f"ERROR: No folders found with required postfix '{postfix}'")
        else:
            print("ERROR: No recently created folders found")
        return None
        
    except Exception as e:
        print(f"Error finding generated folder: {str(e)}")
        return None

def parse_generated_folder(folder_path):
    """Parse all files from the generated folder into a dictionary"""
    code_files = {}
    
    try:
        # Walk through the folder and collect all files
        for root, dirs, files in os.walk(folder_path):
            for file in files:
                # Skip hidden files and cache files
                if file.startswith('.') or file.endswith('.pyc') or '__pycache__' in root:
                    continue
                
                file_path = os.path.join(root, file)
                relative_path = os.path.relpath(file_path, folder_path)
                
                # Read file content based on type
                if file.endswith(('.py', '.txt', '.md', '.yml', '.yaml', '.json', '.sh')):
                    try:
                        with open(file_path, 'r', encoding='utf-8') as f:
                            content = f.read()
                        code_files[relative_path] = content
                    except Exception as e:
                        print(f"Warning: Could not read text file {file_path}: {str(e)}")
                elif file.endswith(('.png', '.jpg', '.jpeg', '.gif', '.pdf')):
                    # For binary files, we'll copy them later
                    code_files[relative_path] = f"[Binary file: {relative_path}]"
                else:
                    # Try to read as text
                    try:
                        with open(file_path, 'r', encoding='utf-8') as f:
                            content = f.read()
                        code_files[relative_path] = content
                    except:
                        # If can't read as text, mark as binary
                        code_files[relative_path] = f"[Binary file: {relative_path}]"
        
        # Ensure essential files are present
        essential_files = ['main_model.py', 'train.py', 'module_test.py', 
                          'simple_training_test.py', 'simple_inference_test.py',
                          'TRAINING_RESULTS.md']
        
        for essential_file in essential_files:
            if essential_file not in code_files:
                # Check if file exists in subdirectories
                found = False
                for file_path in code_files.keys():
                    if file_path.endswith(essential_file):
                        # Copy to root level for consistency
                        code_files[essential_file] = code_files[file_path]
                        found = True
                        break
                
                if not found:
                    print(f"Warning: Essential file {essential_file} not found in generated folder")
        
        # Add requirements.txt if not present
        if 'requirements.txt' not in code_files:
            code_files['requirements.txt'] = """torch>=2.0.0
numpy>=1.24.0
matplotlib>=3.5.0
scikit-learn>=1.2.0
pandas>=1.5.0
tqdm>=4.65.0"""
        
        # Add README if not present
        if 'README.md' not in code_files:
            folder_name = os.path.basename(folder_path)
            code_files['README.md'] = f"""# {folder_name} Implementation

Auto-generated implementation using Claude Code based on the uploaded paper.

## Generated Files

{chr(10).join(['- ' + f for f in sorted(code_files.keys())])}

## Generated on
{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
        
        return code_files
        
    except Exception as e:
        print(f"Error parsing generated folder: {str(e)}")
        return {}

def copy_generated_folder_to_storage(source_folder, target_folder):
    """Copy the entire generated folder to the storage location"""
    try:
        # Create target folder if it doesn't exist
        os.makedirs(target_folder, exist_ok=True)
        
        # Copy all files from source to target
        for root, dirs, files in os.walk(source_folder):
            for file in files:
                # Skip cache files
                if '__pycache__' in root or file.endswith('.pyc'):
                    continue
                    
                source_file = os.path.join(root, file)
                relative_path = os.path.relpath(source_file, source_folder)
                target_file = os.path.join(target_folder, relative_path)
                
                # Create target directory if needed
                os.makedirs(os.path.dirname(target_file), exist_ok=True)
                
                # Copy the file
                shutil.copy2(source_file, target_file)
                
        print(f"Successfully copied generated folder to {target_folder}")
        return True
        
    except Exception as e:
        print(f"Error copying generated folder: {str(e)}")
        return False

def generate_code_with_claude_subprocess(paper_path, paper_filename, working_dir="./", paper_id=None):
    """Generate code implementation using Claude Code subprocess"""
    log_path = None
    try:
        # Validate paper path
        if not os.path.exists(paper_path):
            raise FileNotFoundError(f"Paper file not found: {paper_path}")
        
        # Create logs directory if it doesn't exist
        log_dir = os.path.join(working_dir, "logs", "claude_subprocess")
        os.makedirs(log_dir, exist_ok=True)
        
        # Create log filename with timestamp
        log_timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        log_filename = f"claude_{paper_filename.replace('.pdf', '')}_{log_timestamp}.log"
        log_path = os.path.join(log_dir, log_filename)
        
        # Save prompt to a temporary file to avoid bash escaping issues
        prompt_file = os.path.join(log_dir, f"prompt_{log_timestamp}.txt")
        # Generate unique postfix for this paper processing
        postfix = generate_unique_postfix(paper_filename, paper_id or paper_filename)
        # prompt = f"""Read the paper {paper_path} carefully and implement the model described in the paper. Create a new folder named by the abbreviation of the model followed by _{postfix} and work under that directory. Your implementation should be based on pytorch with clear and debuggable module design. For each module implemented, you should add comment citing (e.g., which section from the paper) and explaining briefly the idea from the original paper. The comment should also specify clearly the shape of input and output of this module. Create a separate module_test.py file to mock input and test each module implemented. Make sure all module tests passed before you combine them into main_model.py. Create train.py to generate mock data to train the model. Comment clearly the math formula of the loss function (e.g.,what is each term, and where it comes from). Create simple_training_test.py to test the training runs with a few steps. You should make a quick training run with light weight version of the model and a small easy-to-learn dataset. Refine your implementation until you see an expected training curve (e.g., at least 80% decreasing of the loss). If there are multiple loss terms, please separate their visualizations and analyse each of them. Record your experiment details (e.g., data generation logic, pattern supposed to be learned by the model, actual observation, visualizations, analysis, and thinking) into TRAINING_RESULTS.md. Lastly, create simple_inference_test.py to mock data and demo how to make predictions."""
        #prompt = f"""Read the paper {paper_path} carefully and implement the model described in the paper. Create a new folder named by the abbreviation of the model and today's date and work under that directory."""
        prompt = f"""Read the paper {paper_path} carefully and implement the model described in the paper. Create a new folder named by the abbreviation of the model followed by _{postfix} and work under that directory. If there is opensource implementation available (e.g., from github), download it and refactor it according to our requirements. Requirements (apply to both from scratch implementation and refactor):
0. if refactor on opensource code, keep all details and do not change any computation, only to refator the code for enhanced readability
1. modules.py/modules_refactor.py: Implement all required modules. The implementation should be based on pytorch with clear and debuggable module design. 
2. modules.py/modules_refactor.py: For each module implemented, you should cite (e.g., from which section in the paper) and explain breifly the function of the module.
3. modules.py/modules_refactor.py: Comment clearly the shape of input and output tensors of the module and for each line of codes.
4. module_tests.py: to mock input and test each module implemented. Make sure all module tests passed before you combine them into main_model.py. 
5. train.py/train_refactor.py: comment clearly the math formula of the loss function (e.g.,what is each term, and where it comes from). 
6. simple_run.py: generate mock data to train the model. You should make a quick training run with light weight version of the model and a small easy-to-learn dataset. 
7. Refine your implementation until you see an expected training curve (e.g., at least 80% decreasing of the loss). 
8. TRAINING_RESULTS.md: Record your experiment details (e.g., data generation logic, pattern supposed to be learned by the model, actual observation, visualizations, analysis, and thinking) into TRAINING_RESULTS.md. If there are multiple loss terms, please seperate their analysis including visualizations.
9. simple_inference_test.py: mock data and demo how to make predictions and the performance of the model.
10. Add a seperate readme to introduce how you implement the paper / refactor based on exisiting codes and user guide. Point out code-paper inconsistency issues if you find opensource implementation contains details that are different from what the paper proposes."""
        
        # Write prompt to file
        with open(prompt_file, 'w') as f:
            f.write(prompt)
        
        # Build the Claude command - read prompt from file to avoid escaping issues
        cmd = [
            "claude",
            "-p", prompt,  # Use @ to read from file
            "--model","opus",
            "--output-format", "text",
            "--append-system-prompt", "You are an expertised deep learning researcher",
            "--allowedTools", "Bash,Read,Write,WebSearch,Edit,MultiEdit,NotebookEdit,WebFetch",
            "--permission-mode", "acceptEdits",
            "--verbose"
        ]
        
        # Set up environment variables for the subprocess
        env = os.environ.copy()
        api_key = os.getenv('ANTHROPIC_API_KEY')
        base_url = os.getenv('ANTHROPIC_BASE_URL')
        env["ANTHROPIC_API_KEY"] = api_key
        env["ANTHROPIC_BASE_URL"] = base_url
        
        # Record the timestamp before running
        before_timestamp = datetime.now()
        
        print(f"Running Claude Code subprocess for paper: {paper_path}")
        print(f"Working directory: {working_dir}")
        print(f"Log file: {log_path}")
        print(f"API Key: {api_key[:20]}...")
        print(f"Base URL: {base_url}")
        print("-" * 80)
        
        # Write initial log information
        with open(log_path, 'w') as log_file:
            log_file.write(f"=== Claude Code Subprocess Log ===\n")
            log_file.write(f"Timestamp: {before_timestamp}\n")
            log_file.write(f"Paper: {paper_path}\n")
            log_file.write(f"Working Directory: {working_dir}\n")
            log_file.write(f"Prompt File: {prompt_file}\n")
            log_file.write(f"Environment Variables:\n")
            log_file.write(f"  ANTHROPIC_API_KEY: {api_key[:20]}...\n")
            log_file.write(f"  ANTHROPIC_BASE_URL: {base_url}\n")
            log_file.write(f"\n=== Command Executed ===\n")
            log_file.write(f"Command: {' '.join(cmd)}\n")
            log_file.write(f"\n=== Execution Output ===\n")
        
        # Execute the subprocess
        print("Executing Claude command...")
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
            env=env,
            cwd=working_dir,
            timeout=3600  # 1hr timeout
        )
        
        # Write complete output to log file
        with open(log_path, 'a') as log_file:
            log_file.write(f"\n=== Return Code ===\n")
            log_file.write(f"{result.returncode}\n")
            log_file.write(f"\n=== STDOUT ===\n")
            log_file.write(result.stdout if result.stdout else "[No stdout output]\n")
            log_file.write(f"\n=== STDERR ===\n")
            log_file.write(result.stderr if result.stderr else "[No stderr output]\n")
            log_file.write(f"\n=== Execution Completed ===\n")
            log_file.write(f"End Timestamp: {datetime.now()}\n")
        
        # Also save a summary
        summary_path = os.path.join(log_dir, "latest_run_summary.txt")
        with open(summary_path, 'w') as summary_file:
            summary_file.write(f"Latest Run: {log_filename}\n")
            summary_file.write(f"Paper: {paper_filename}\n")
            summary_file.write(f"Return Code: {result.returncode}\n")
            summary_file.write(f"Success: {'Yes' if result.returncode == 0 else 'No'}\n")
            if result.returncode != 0:
                summary_file.write(f"\nError Preview:\n")
                summary_file.write(result.stderr[:500] if result.stderr else "[No error output]")
        
        # Check if the command was successful
        if result.returncode != 0:
            print(f"Claude Code subprocess failed with return code: {result.returncode}")
            print(f"Check log file for details: {log_path}")
            print(f"\n--- STDOUT Preview ---")
            print(result.stdout[:500] if result.stdout else "[No stdout output]")
            print(f"\n--- STDERR Preview ---")
            print(result.stderr[:500] if result.stderr else "[No stderr output]")
            print(f"\nFull output saved to: {log_path}")
            raise Exception(f"Claude Code subprocess failed. Check log: {log_path}")
        
        print("Claude Code subprocess completed successfully!")
        
        # Find the generated folder
        generated_folder = find_generated_folder(working_dir, paper_filename, before_timestamp, postfix)
        
        if not generated_folder:
            raise Exception("Could not find the generated folder after Claude Code execution")
        
        print(f"Found generated folder: {generated_folder}")
        
        # Parse the generated files
        code_files = parse_generated_folder(generated_folder)
        
        # Clean up prompt file
        try:
            os.remove(prompt_file)
        except:
            pass
        
        return code_files, generated_folder, postfix
        
    except subprocess.TimeoutExpired:
        error_msg = f"Claude Code subprocess timed out after 1 hour for paper: {paper_filename}"
        print(error_msg)
        
        # Add timeout info to log if available
        if log_path:
            try:
                with open(log_path, 'a') as log_file:
                    log_file.write(f"\n=== TIMEOUT ERROR ===\n")
                    log_file.write(f"Process timed out after 1 hour\n")
                    log_file.write(f"End Timestamp: {datetime.now()}\n")
            except:
                pass
                
        raise Exception(f"Code generation timed out (1 hour limit). Log: {log_path}")
    except Exception as e:
        error_msg = f"Error in Claude Code subprocess for {paper_filename}: {str(e)}"
        print(error_msg)
        
        # Try to read the log file to get more detailed error information
        detailed_error = str(e)
        if log_path and os.path.exists(log_path):
            try:
                with open(log_path, 'r') as log_file:
                    log_content = log_file.read()
                    
                # Extract relevant error information from log
                if "STDERR" in log_content:
                    stderr_section = log_content.split("=== STDERR ===")[-1].split("=== Execution Completed ===")[0].strip()
                    if stderr_section and stderr_section != "[No stderr output]":
                        detailed_error = f"Claude CLI Error: {stderr_section[:500]}..."  # Limit length
                
                if "Return Code" in log_content:
                    return_code_section = log_content.split("=== Return Code ===")[-1].split("\n")[1].strip()
                    if return_code_section and return_code_section != "0":
                        detailed_error = f"Process failed with return code {return_code_section}. {detailed_error}"
                        
            except Exception as log_error:
                print(f"Could not read log file {log_path}: {log_error}")
        
        # Include log path in error for debugging
        if log_path:
            detailed_error = f"{detailed_error}\n\nLog file: {log_path}"
            
        raise Exception(detailed_error)

def generate_code_with_claude(paper_path, paper_filename, paper_id=None):
    """Main function to generate code - uses subprocess with optional mock fallback"""
    try:
        # Try subprocess-based Claude Code
        code_files, generated_folder, postfix = generate_code_with_claude_subprocess(paper_path, paper_filename, paper_id=paper_id)
        return code_files, generated_folder, postfix
    except Exception as e:
        print(f"Subprocess method failed: {str(e)}")
        
        if ENABLE_FALLBACK:
            print("Falling back to mock implementation...")
            # Fallback to mock implementation
            mock_postfix = generate_unique_postfix(paper_filename, paper_id or paper_filename)
            return generate_mock_code(paper_filename), None, mock_postfix
        else:
            print("Fallback is disabled. Raising exception.")
            raise  # Re-raise the original exception

def parse_claude_response(response_text, folder_name):
    """Parse Claude's response to extract individual code files"""
    code_files = {}
    
    # Enhanced patterns for code blocks in Claude responses
    # Pattern 1: ```filename.py or ```python filename.py
    # Pattern 2: File: filename.py or # filename.py
    # Pattern 3: ```python\n# filename.py at start of code block
    
    # First, try to extract code blocks with explicit filenames
    # Pattern for ```python filename.py or ```filename.py
    code_blocks = re.findall(r'```(?:python|py)?\s+([^\n]+\.(?:py|txt|md))\n(.*?)```', response_text, re.DOTALL)
    
    for filename, code in code_blocks:
        filename = filename.strip()
        code_files[filename] = code.strip()
    
    # Also extract code blocks that might have filename as comment
    generic_blocks = re.findall(r'```(?:python|py)?\n(.*?)```', response_text, re.DOTALL)
    
    for code in generic_blocks:
        # Check if first line is a filename comment
        lines = code.strip().split('\n')
        if lines and lines[0].startswith('#') and '.py' in lines[0]:
            filename = lines[0].replace('#', '').strip()
            code_content = '\n'.join(lines[1:]).strip()
            if filename not in code_files and code_content:
                code_files[filename] = code_content
        else:
            # Try to identify file type from content
            code_lower = code.lower()[:200]
            
            # Skip if this code block was already captured
            if any(code.strip() == existing_code for existing_code in code_files.values()):
                continue
            
            # Identify file based on content
            if 'class' in code_lower and 'nn.module' in code_lower and 'main_model.py' not in code_files:
                code_files['main_model.py'] = code.strip()
            elif 'def train' in code_lower and 'train.py' not in code_files:
                code_files['train.py'] = code.strip()
            elif 'test' in code_lower and 'module' in code_lower and 'module_test.py' not in code_files:
                code_files['module_test.py'] = code.strip()
            elif 'test' in code_lower and 'training' in code_lower and 'simple_training_test.py' not in code_files:
                code_files['simple_training_test.py'] = code.strip()
            elif 'test' in code_lower and 'inference' in code_lower and 'simple_inference_test.py' not in code_files:
                code_files['simple_inference_test.py'] = code.strip()
            elif code.strip() and not any(key in code_files for key in ['main_model.py', 'train.py']):
                # Generic code file
                code_files[f'code_{len(code_files)}.py'] = code.strip()
    
    # Look for TRAINING_RESULTS.md content
    # Pattern 1: # TRAINING_RESULTS.md followed by content
    # Pattern 2: ```markdown TRAINING_RESULTS.md
    md_patterns = [
        r'#{1,3}\s*TRAINING_RESULTS\.md\s*\n(.*?)(?=\n#{1,3}\s|\n```|\Z)',
        r'```(?:markdown|md)\s+TRAINING_RESULTS\.md\n(.*?)```',
        r'TRAINING_RESULTS\.md:?\s*\n(.*?)(?=\n#{1,3}\s|\n```|\Z)'
    ]
    
    for pattern in md_patterns:
        md_match = re.search(pattern, response_text, re.DOTALL)
        if md_match:
            code_files['TRAINING_RESULTS.md'] = md_match.group(1).strip()
            break
    
    # Extract requirements.txt if present
    req_patterns = [
        r'```(?:text)?\s*requirements\.txt\n(.*?)```',
        r'requirements\.txt:?\s*\n(.*?)(?=\n```|\n#|\Z)'
    ]
    
    for pattern in req_patterns:
        req_match = re.search(pattern, response_text, re.DOTALL)
        if req_match:
            code_files['requirements.txt'] = req_match.group(1).strip()
            break
    
    # Add default requirements.txt if not present
    if 'requirements.txt' not in code_files:
        code_files['requirements.txt'] = """torch>=2.0.0
numpy>=1.24.0
matplotlib>=3.5.0
scikit-learn>=1.2.0
pandas>=1.5.0
tqdm>=4.65.0"""
    
    # Add a comprehensive README if not present
    if 'README.md' not in code_files:
        code_files['README.md'] = f"""# {folder_name} Implementation

Auto-generated implementation using Claude Code API based on the uploaded paper.

## Project Structure

- `main_model.py`: Core model implementation with architecture from the paper
- `module_test.py`: Unit tests for individual model components
- `train.py`: Training script with loss functions and optimization
- `simple_training_test.py`: Lightweight training test with mock data
- `simple_inference_test.py`: Inference demonstration
- `TRAINING_RESULTS.md`: Experimental results and analysis

## Setup

1. Create a virtual environment:
```bash
python -m venv venv
source venv/bin/activate  # On Windows: venv\\Scripts\\activate
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

## Usage

### 1. Test Individual Modules
```bash
python module_test.py
```

### 2. Run Training Test
```bash
python simple_training_test.py
```

### 3. Run Inference Demo
```bash
python simple_inference_test.py
```

### 4. Full Training (if applicable)
```bash
python train.py
```

## Implementation Notes

This code was automatically generated by Claude Code based on the paper's methodology.
The implementation includes:
- Clear module design with input/output shape documentation
- Comments citing relevant paper sections
- Test coverage for all components
- Training visualization and analysis

## Generated on
{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
"""
    
    return code_files

def generate_mock_code(paper_filename):
    """Generate mock code content as fallback"""
    code_snippets = [
        "import torch\nimport torch.nn as nn\nimport numpy as np\n\nclass Model(nn.Module):\n    def __init__(self):\n        super(Model, self).__init__()\n        self.conv1 = nn.Conv2d(3, 64, 3)\n        self.pool = nn.MaxPool2d(2, 2)\n        self.fc1 = nn.Linear(64 * 14 * 14, 128)\n        self.fc2 = nn.Linear(128, 10)\n    \n    def forward(self, x):\n        x = self.pool(F.relu(self.conv1(x)))\n        x = x.view(-1, 64 * 14 * 14)\n        x = F.relu(self.fc1(x))\n        x = self.fc2(x)\n        return x",
        "def train_model(model, dataloader, epochs=10):\n    optimizer = torch.optim.Adam(model.parameters(), lr=0.001)\n    criterion = nn.CrossEntropyLoss()\n    \n    for epoch in range(epochs):\n        for batch_idx, (data, target) in enumerate(dataloader):\n            optimizer.zero_grad()\n            output = model(data)\n            loss = criterion(output, target)\n            loss.backward()\n            optimizer.step()\n        print(f'Epoch {epoch+1}/{epochs} completed')",
        "import pandas as pd\nimport matplotlib.pyplot as plt\n\ndef analyze_results(results_path):\n    df = pd.read_csv(results_path)\n    plt.figure(figsize=(10, 6))\n    plt.plot(df['epoch'], df['train_loss'], label='Train Loss')\n    plt.plot(df['epoch'], df['val_loss'], label='Validation Loss')\n    plt.xlabel('Epoch')\n    plt.ylabel('Loss')\n    plt.legend()\n    plt.savefig('loss_curves.png')\n    return df"
    ]
    
    return {
        "main.py": code_snippets[0],
        "train.py": code_snippets[1],
        "utils.py": f"# Utility functions for {paper_filename}\n\ndef preprocess_data(data):\n    return data.reshape(-1, 1)\n\ndef postprocess_results(results):\n    return results.argmax(axis=1)",
        "requirements.txt": "torch>=1.9.0\nnumpy>=1.19.0\npandas>=1.3.0\nmatplotlib>=3.4.0\nscikit-learn>=0.24.0",
        "README.md": f"# Code Implementation for {paper_filename}\n\nThis is an auto-generated implementation based on the paper.\n\n## Installation\n```bash\npip install -r requirements.txt\n```\n\n## Usage\n```python\npython main.py\n```"
    }

@celery_app.task
def check_and_promote_pending_tasks():
    """Periodic task to check and promote pending tasks (fallback mechanism)"""
    try:
        promoted = promote_pending_tasks()
        if promoted:
            print("Successfully promoted a pending task")
        return {"promoted": promoted}
    except Exception as e:
        print(f"Error in periodic task promotion: {str(e)}")
        return {"error": str(e)}

@celery_app.task
def process_paper(paper_id, paper_path, pre_promoted=False):
    """Process paper using Claude Code subprocess or mock implementation with concurrency control"""
    db = SessionLocal()
    paper = None
    generated_folder = None
    postfix = None
    
    # Redis-based concurrency control
    lock_acquired = False
    
    try:
        paper = db.query(Paper).filter(Paper.id == paper_id).first()
        if not paper:
            return {"error": "Paper not found"}
        
        if pre_promoted:
            # Task was already promoted, slot is already reserved
            lock_acquired = True
            paper.status = TaskStatus.PROCESSING
            db.commit()
            print(f"Starting pre-promoted paper: {paper.filename} (Paper ID: {paper_id})")
            
            # Get current count for logging
            current_count = redis_client.get("processing_count") or 0
            print(f"Current concurrent processing slots used: {current_count}/{MAX_CONCURRENT_PROCESSING}")
        else:
            # Try to acquire a processing slot using Redis
            current_count = redis_client.incr("processing_count")
            
            if current_count > MAX_CONCURRENT_PROCESSING:
                # Too many concurrent processes, decrement and wait
                redis_client.decr("processing_count")
                paper.status = TaskStatus.PENDING
                db.commit()
                print(f"Too many concurrent processes ({current_count-1}/{MAX_CONCURRENT_PROCESSING}). Task {paper_id} queued as PENDING...")
                
                # Try to promote any pending tasks immediately (in case there was a race condition)
                promote_pending_tasks()
                
                return {"status": "queued", "message": "Task queued due to concurrency limit"}
            
            lock_acquired = True
            paper.status = TaskStatus.PROCESSING
            db.commit()
            
            print(f"Processing paper: {paper.filename} (Paper ID: {paper_id})")
            print(f"Current concurrent processing slots used: {current_count}/{MAX_CONCURRENT_PROCESSING}")
        
        # Generate code using subprocess or mock
        start_time = time.time()
        
        try:
            # Try subprocess method
            code_files, generated_folder, postfix = generate_code_with_claude_subprocess(paper_path, paper.filename, paper_id=paper_id)
            print(f"Successfully generated code using subprocess. Folder: {generated_folder}, Postfix: {postfix}")
            
            # Generate target folder path in storage with postfix
            if generated_folder:
                folder_basename = os.path.basename(generated_folder)
                code_folder = f"storage/codes/paper_{paper_id}_{folder_basename}"
            else:
                # Fallback naming with postfix
                model_abbr = ''.join([w[0].upper() for w in paper.filename.replace('.pdf', '').split('_')[:3]])
                code_folder = f"storage/codes/paper_{paper_id}_{model_abbr}_{postfix}"
            
            # Copy the generated folder to storage
            if generated_folder and os.path.exists(generated_folder):
                copy_generated_folder_to_storage(generated_folder, code_folder)
            else:
                # Save code files manually if no folder found
                os.makedirs(code_folder, exist_ok=True)
                for filename, content in code_files.items():
                    if not content.startswith('[Binary file:'):
                        file_path = os.path.join(code_folder, filename)
                        # Create subdirectories if filename contains path
                        if '/' in filename:
                            os.makedirs(os.path.dirname(file_path), exist_ok=True)
                        with open(file_path, 'w') as f:
                            f.write(content)
                            
        except Exception as subprocess_error:
            print(f"Subprocess method failed: {str(subprocess_error)}")
            
            if ENABLE_FALLBACK:
                print("Falling back to mock implementation...")
                
                # Use mock implementation as fallback
                code_files = generate_mock_code(paper.filename)
                postfix = generate_unique_postfix(paper.filename, paper_id)
                
                # Generate code folder path for fallback with postfix
                model_abbr = ''.join([w[0].upper() for w in paper.filename.replace('.pdf', '').split('_')[:3]])
                code_folder = f"storage/codes/paper_{paper_id}_{model_abbr}_{postfix}"
                os.makedirs(code_folder, exist_ok=True)
                
                # Save generated code files
                for filename, content in code_files.items():
                    file_path = os.path.join(code_folder, filename)
                    # Create subdirectories if filename contains path
                    if '/' in filename:
                        os.makedirs(os.path.dirname(file_path), exist_ok=True)
                    with open(file_path, 'w') as f:
                        f.write(content)
                        
                # Add fallback notice to paper's error message for transparency
                paper.error_message = f"Note: Used fallback implementation due to Claude CLI error: {str(subprocess_error)}"
            else:
                print("Fallback is disabled. Marking task as failed.")
                # Store detailed error information
                paper.error_message = f"Claude Code generation failed: {str(subprocess_error)}"
                raise subprocess_error  # Re-raise the original exception
        
        processing_time = int(time.time() - start_time)
        
        # Update database
        paper.status = TaskStatus.COMPLETED
        paper.code_path = code_folder
        paper.processing_time = processing_time
        db.commit()
        
        print(f"Successfully processed paper. Code saved to: {code_folder}")
        
        return {"status": "success", "code_path": code_folder}
        
    except Exception as e:
        error_message = f"Error processing paper {paper.filename if paper else 'unknown'}: {str(e)}"
        print(error_message)
        
        if paper:
            paper.status = TaskStatus.FAILED
            # Store detailed error information including any log file references
            paper.error_message = str(e) if len(str(e)) < 1000 else str(e)[:1000] + "... (truncated)"
            db.commit()
        
        return {"error": str(e)}
    finally:
        # Always release the processing slot and try to promote pending tasks
        try:
            if lock_acquired:
                redis_client.decr("processing_count")
                print(f"Released processing slot. Current count: {redis_client.get('processing_count')}")
                # Try to promote a pending task
                try:
                    promote_pending_tasks()
                except Exception as promote_error:
                    print(f"Warning: Failed to promote pending tasks: {promote_error}")
        except Exception as cleanup_error:
            print(f"Warning: Error during cleanup: {cleanup_error}")
        finally:
            try:
                db.close()
            except:
                pass  # Ignore database close errors

# Initialize queue state when the module is loaded (Celery worker startup)
if __name__ != "__main__":  # Only run when imported, not when script is run directly
    try:
        initialize_queue_on_startup()
    except Exception as e:
        print(f"Startup queue initialization error: {e}")