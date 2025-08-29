from fastapi import FastAPI, File, UploadFile, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import Session
from typing import List, Optional
import os
import shutil
from datetime import datetime
import uuid

from database import get_db, init_db, Paper, TaskStatus
from tasks import process_paper

app = FastAPI(title="Paper2Code Service")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 允许所有来源，生产环境应该限制
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

UPLOAD_DIR = "storage/papers"
os.makedirs(UPLOAD_DIR, exist_ok=True)

@app.on_event("startup")
async def startup_event():
    init_db()

@app.post("/api/upload")
async def upload_paper(files: List[UploadFile] = File(...), db: Session = Depends(get_db)):
    """上传单个或多个论文PDF"""
    uploaded_papers = []
    
    for file in files:
        if not file.filename.endswith('.pdf'):
            continue
            
        # 保存文件
        file_id = str(uuid.uuid4())
        file_path = os.path.join(UPLOAD_DIR, f"{file_id}_{file.filename}")
        
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        # 创建数据库记录
        paper = Paper(
            filename=file.filename,
            title=file.filename.replace('.pdf', ''),
            file_path=file_path,  # 修改为file_path而不是paper_path
            status=TaskStatus.PENDING
        )
        db.add(paper)
        db.commit()
        db.refresh(paper)
        
        # 添加到处理队列
        process_paper.delay(paper.id, file_path)
        
        uploaded_papers.append({
            "id": paper.id,
            "filename": paper.filename,
            "status": paper.status.value
        })
    
    return {"message": f"Uploaded {len(uploaded_papers)} papers", "papers": uploaded_papers}

@app.get("/api/papers")
async def get_papers(
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    skip: int = Query(0),
    limit: int = Query(20),
    db: Session = Depends(get_db)
):
    """获取论文列表，支持筛选和搜索"""
    query = db.query(Paper)
    
    if status:
        try:
            status_enum = TaskStatus(status)
            query = query.filter(Paper.status == status_enum)
        except ValueError:
            pass
    
    if search:
        query = query.filter(Paper.title.contains(search))
    
    total = query.count()
    papers = query.offset(skip).limit(limit).all()
    
    return {
        "total": total,
        "papers": [
            {
                "id": p.id,
                "title": p.title,
                "filename": p.filename,
                "upload_time": p.upload_time.isoformat(),
                "status": p.status.value,
                "code_path": p.code_path,
                "error_message": p.error_message,
                "processing_time": p.processing_time
            }
            for p in papers
        ]
    }

@app.get("/api/paper/{paper_id}")
async def get_paper_detail(paper_id: int, db: Session = Depends(get_db)):
    """获取单个论文详情"""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    
    code_files = []
    if paper.code_path and os.path.exists(paper.code_path):
        for root, dirs, files in os.walk(paper.code_path):
            for file in files:
                rel_path = os.path.relpath(os.path.join(root, file), paper.code_path)
                code_files.append(rel_path)
    
    return {
        "id": paper.id,
        "title": paper.title,
        "filename": paper.filename,
        "upload_time": paper.upload_time.isoformat(),
        "status": paper.status.value,
        "code_path": paper.code_path,
        "code_files": code_files,
        "error_message": paper.error_message,
        "processing_time": paper.processing_time
    }

@app.get("/api/paper/{paper_id}/code/{file_path:path}")
async def get_code_file(paper_id: int, file_path: str, db: Session = Depends(get_db)):
    """获取生成的代码文件内容"""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper or not paper.code_path:
        raise HTTPException(status_code=404, detail="Code not found")
    
    # 安全检查：防止路径遍历攻击
    if '..' in file_path or file_path.startswith('/'):
        raise HTTPException(status_code=400, detail="Invalid file path")
    
    full_path = os.path.join(paper.code_path, file_path)
    if not os.path.exists(full_path):
        raise HTTPException(status_code=404, detail="File not found")
    
    # 检查文件类型
    file_extension = file_path.lower().split('.')[-1] if '.' in file_path else ''
    
    # 对于图片文件，直接返回文件响应
    if file_extension in ['png', 'jpg', 'jpeg', 'gif', 'svg', 'bmp', 'webp']:
        # 设置正确的媒体类型
        media_type_map = {
            'png': 'image/png',
            'jpg': 'image/jpeg',
            'jpeg': 'image/jpeg',
            'gif': 'image/gif',
            'svg': 'image/svg+xml',
            'bmp': 'image/bmp',
            'webp': 'image/webp'
        }
        media_type = media_type_map.get(file_extension, 'application/octet-stream')
        return FileResponse(full_path, media_type=media_type)
    
    # 对于文本文件，返回内容
    try:
        with open(full_path, 'r', encoding='utf-8') as f:
            content = f.read()
        return {"content": content, "filename": os.path.basename(file_path)}
    except UnicodeDecodeError:
        # 如果不是文本文件，返回二进制文件信息
        return {"content": f"[Binary file: {file_path}]", "is_binary": True, "filename": os.path.basename(file_path)}

@app.get("/api/paper/{paper_id}/preview")
async def preview_paper(paper_id: int, db: Session = Depends(get_db)):
    """Preview original paper PDF inline"""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper or not os.path.exists(paper.file_path):
        raise HTTPException(status_code=404, detail="Paper file not found")
    
    return FileResponse(
        paper.file_path, 
        filename=paper.filename,
        media_type="application/pdf",
        headers={"Content-Disposition": "inline"}
    )

@app.get("/api/paper/{paper_id}/download")
async def download_paper(paper_id: int, db: Session = Depends(get_db)):
    """下载原始论文PDF"""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper or not os.path.exists(paper.file_path):
        raise HTTPException(status_code=404, detail="Paper file not found")
    
    return FileResponse(paper.file_path, filename=paper.filename)

@app.get("/api/paper/{paper_id}/download-code")
async def download_code(paper_id: int, db: Session = Depends(get_db)):
    """下载生成的代码（压缩包）"""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper or not paper.code_path:
        raise HTTPException(status_code=404, detail="Code not found")
    
    # 创建压缩包
    zip_path = f"/tmp/code_{paper_id}.zip"
    shutil.make_archive(zip_path.replace('.zip', ''), 'zip', paper.code_path)
    
    return FileResponse(zip_path, filename=f"{paper.title}_code.zip")

@app.get("/api/paper/{paper_id}/logs")
async def get_paper_logs(paper_id: int, db: Session = Depends(get_db)):
    """获取论文处理的日志文件信息"""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    
    # 查找相关的日志文件
    log_dir = "logs/claude_subprocess"
    if not os.path.exists(log_dir):
        return {"logs": [], "message": "No log directory found"}
    
    # 搜索包含论文名称的日志文件
    paper_name = paper.filename.replace('.pdf', '')
    log_files = []
    
    try:
        for filename in os.listdir(log_dir):
            if filename.endswith('.log') and paper_name.lower() in filename.lower():
                log_path = os.path.join(log_dir, filename)
                if os.path.isfile(log_path):
                    # 获取文件信息
                    stat = os.stat(log_path)
                    log_files.append({
                        "filename": filename,
                        "path": log_path,
                        "size": stat.st_size,
                        "modified": datetime.fromtimestamp(stat.st_mtime).isoformat()
                    })
        
        # 按修改时间排序（最新的在前）
        log_files.sort(key=lambda x: x["modified"], reverse=True)
        
        return {"logs": log_files}
    except Exception as e:
        return {"logs": [], "error": str(e)}

@app.get("/api/paper/{paper_id}/download-log")
async def download_log(paper_id: int, filename: str, db: Session = Depends(get_db)):
    """下载指定的日志文件"""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    
    # 验证文件名安全性（防止路径遍历攻击）
    if '..' in filename or '/' in filename or '\\' in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    
    log_path = os.path.join("logs/claude_subprocess", filename)
    
    # 验证文件是否存在且与该论文相关
    paper_name = paper.filename.replace('.pdf', '')
    if not os.path.exists(log_path) or paper_name.lower() not in filename.lower():
        raise HTTPException(status_code=404, detail="Log file not found")
    
    return FileResponse(log_path, filename=filename, media_type='text/plain')

@app.get("/api/paper/{paper_id}/log-content")
async def get_log_content(paper_id: int, filename: str = None, db: Session = Depends(get_db)):
    """获取日志文件内容用于在页面中显示"""
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    
    # 如果没有指定文件名，尝试找到最新的日志文件
    if not filename:
        log_dir = "logs/claude_subprocess"
        if not os.path.exists(log_dir):
            raise HTTPException(status_code=404, detail="No log directory found")
        
        paper_name = paper.filename.replace('.pdf', '')
        log_files = []
        
        for fname in os.listdir(log_dir):
            if fname.endswith('.log') and paper_name.lower() in fname.lower():
                log_path = os.path.join(log_dir, fname)
                if os.path.isfile(log_path):
                    stat = os.stat(log_path)
                    log_files.append({
                        "filename": fname,
                        "path": log_path,
                        "modified": stat.st_mtime
                    })
        
        if not log_files:
            raise HTTPException(status_code=404, detail="No log files found")
        
        # 使用最新的日志文件
        log_files.sort(key=lambda x: x["modified"], reverse=True)
        filename = log_files[0]["filename"]
    
    # 验证文件名安全性
    if '..' in filename or '/' in filename or '\\' in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    
    log_path = os.path.join("logs/claude_subprocess", filename)
    
    # 验证文件是否存在且与该论文相关
    paper_name = paper.filename.replace('.pdf', '')
    if not os.path.exists(log_path) or paper_name.lower() not in filename.lower():
        raise HTTPException(status_code=404, detail="Log file not found")
    
    try:
        with open(log_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # 解析日志内容，提取关键信息
        parsed_content = parse_log_content(content)
        
        return {
            "filename": filename,
            "content": content,
            "parsed": parsed_content,
            "size": len(content)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error reading log file: {str(e)}")

def parse_log_content(content):
    """解析日志内容，提取关键错误信息"""
    parsed = {
        "return_code": None,
        "stderr": None,
        "stdout": None,
        "command": None,
        "error_summary": None
    }
    
    try:
        # 提取返回码
        if "=== Return Code ===" in content:
            return_code_section = content.split("=== Return Code ===")[1].split("\n")[1].strip()
            parsed["return_code"] = return_code_section
        
        # 提取STDERR
        if "=== STDERR ===" in content:
            stderr_section = content.split("=== STDERR ===")[1]
            if "=== Execution Completed ===" in stderr_section:
                stderr_section = stderr_section.split("=== Execution Completed ===")[0]
            parsed["stderr"] = stderr_section.strip()
        
        # 提取STDOUT
        if "=== STDOUT ===" in content:
            stdout_section = content.split("=== STDOUT ===")[1]
            if "=== STDERR ===" in stdout_section:
                stdout_section = stdout_section.split("=== STDERR ===")[0]
            parsed["stdout"] = stdout_section.strip()
        
        # 提取执行的命令
        if "=== Command Executed ===" in content:
            command_section = content.split("=== Command Executed ===")[1]
            if "=== Execution Output ===" in command_section:
                command_section = command_section.split("=== Execution Output ===")[0]
            parsed["command"] = command_section.strip()
        
        # 生成错误摘要
        if parsed["return_code"] and parsed["return_code"] != "0":
            error_parts = []
            error_parts.append(f"Process failed with return code {parsed['return_code']}")
            
            if parsed["stderr"] and parsed["stderr"] not in ["[No stderr output]", ""]:
                # 提取STDERR的前几行作为摘要
                stderr_lines = parsed["stderr"].split('\n')[:5]
                error_parts.append("Error output: " + '\n'.join(stderr_lines))
            
            parsed["error_summary"] = '\n\n'.join(error_parts)
    
    except Exception as e:
        parsed["error_summary"] = f"Error parsing log content: {str(e)}"
    
    return parsed

@app.get("/api/stats")
async def get_stats(db: Session = Depends(get_db)):
    """获取统计信息"""
    total = db.query(Paper).count()
    pending = db.query(Paper).filter(Paper.status == TaskStatus.PENDING).count()
    processing = db.query(Paper).filter(Paper.status == TaskStatus.PROCESSING).count()
    completed = db.query(Paper).filter(Paper.status == TaskStatus.COMPLETED).count()
    failed = db.query(Paper).filter(Paper.status == TaskStatus.FAILED).count()
    
    return {
        "total": total,
        "pending": pending,
        "processing": processing,
        "completed": completed,
        "failed": failed
    }

@app.delete("/api/paper/{paper_id}")
async def delete_paper(paper_id: int, db: Session = Depends(get_db)):
    """删除论文及其相关文件和记录"""
    # 查找论文记录
    paper = db.query(Paper).filter(Paper.id == paper_id).first()
    if not paper:
        raise HTTPException(status_code=404, detail="Paper not found")
    
    # 删除PDF文件
    if paper.file_path and os.path.exists(paper.file_path):
        try:
            os.remove(paper.file_path)
            print(f"Deleted PDF file: {paper.file_path}")
        except Exception as e:
            print(f"Error deleting PDF file: {str(e)}")
    
    # 删除代码文件夹
    if paper.code_path and os.path.exists(paper.code_path):
        try:
            shutil.rmtree(paper.code_path)
            print(f"Deleted code folder: {paper.code_path}")
        except Exception as e:
            print(f"Error deleting code folder: {str(e)}")
    
    # 删除数据库记录
    db.delete(paper)
    db.commit()
    
    return {"message": f"Paper '{paper.title}' and all associated files have been deleted"}

@app.delete("/api/papers/batch")
async def delete_papers_batch(paper_ids: List[int], db: Session = Depends(get_db)):
    """批量删除多个论文"""
    deleted_count = 0
    errors = []
    
    for paper_id in paper_ids:
        try:
            paper = db.query(Paper).filter(Paper.id == paper_id).first()
            if paper:
                # 删除PDF文件
                if paper.file_path and os.path.exists(paper.file_path):
                    os.remove(paper.file_path)
                
                # 删除代码文件夹
                if paper.code_path and os.path.exists(paper.code_path):
                    shutil.rmtree(paper.code_path)
                
                # 删除数据库记录
                db.delete(paper)
                deleted_count += 1
        except Exception as e:
            errors.append({"paper_id": paper_id, "error": str(e)})
    
    db.commit()
    
    return {
        "deleted": deleted_count,
        "errors": errors,
        "message": f"Deleted {deleted_count} papers"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)