# Paper2Code Service

一个将学术论文自动转换为代码实现的服务系统。用户上传PDF论文，系统通过Claude API生成对应的代码实现。

## 功能特性

- 📄 **批量上传**: 支持单个或批量PDF论文上传
- 🔄 **异步处理**: 使用Celery任务队列异步处理论文
- 🔍 **搜索过滤**: 支持按标题搜索和状态筛选
- 💾 **数据持久化**: SQLite数据库存储论文和代码信息
- 📊 **实时状态**: 实时显示处理状态和统计信息
- 💻 **代码预览**: 在线预览生成的代码文件
- ⬇️ **下载功能**: 支持下载原始论文和生成的代码包

## 技术栈

### 后端
- **FastAPI**: 高性能异步Web框架
- **Celery**: 分布式任务队列
- **Redis**: 消息队列broker
- **SQLAlchemy**: ORM数据库框架
- **SQLite**: 轻量级数据库

### 前端
- **React**: 前端框架
- **react-dropzone**: 文件拖拽上传
- **axios**: HTTP客户端

## 安装部署

### 前置要求

- Python 3.8+
- Node.js 14+
- Redis

### 1. 安装Redis

```bash
# macOS
brew install redis
brew services start redis

# Ubuntu/Debian
sudo apt-get install redis-server
sudo systemctl start redis

# 或直接运行
redis-server
```

### 2. 安装后端依赖

```bash
cd paper2code-service/backend
pip install -r requirements.txt
```

### 3. 安装前端依赖

```bash
cd paper2code-service/frontend
npm install
```

## 使用方法

### 快速启动（推荐）

```bash
cd paper2code-service
./start.sh
```

服务启动后访问:
- 前端界面: http://localhost:3000
- API文档: http://localhost:8000/docs

### 端口配置

支持通过环境变量配置端口：

```bash
# 使用自定义端口启动
FRONTEND_PORT=3001 BACKEND_PORT=8001 ./start.sh

# 或设置环境变量
export FRONTEND_PORT=3001
export BACKEND_PORT=8001
export MAX_CONCURRENT_PROCESSING=4
export ENABLE_FALLBACK=false  # 禁用fallback机制（默认禁用）
./start.sh
```

### 环境变量配置说明

- `FRONTEND_PORT`: 前端服务端口（默认: 3000）
- `BACKEND_PORT`: 后端API端口（默认: 8000）
- `MAX_CONCURRENT_PROCESSING`: 最大并发处理任务数（默认: 2）
- `ENABLE_FALLBACK`: 是否启用fallback机制（默认: false）
  - `true/1/yes/on`: 启用fallback，Claude Code失败时使用模拟实现
  - `false/0/no/off`: 禁用fallback，Claude Code失败时直接标记任务失败

### WSL网络配置

如果在WSL中运行服务，需要配置端口转发才能从Windows主机网络访问：

#### 自动获取配置命令
运行 `./start.sh` 后，输出会显示具体的PowerShell命令，例如：
```
=== WSL Network Setup ===
WSL Internal IP: 172.23.166.174

To access from Windows host network (192.168.18.109):
Run in Windows PowerShell as Administrator:
netsh interface portproxy add v4tov4 listenport=3000 listenaddress=0.0.0.0 connectport=3000 connectaddress=172.23.166.174
netsh interface portproxy add v4tov4 listenport=8000 listenaddress=0.0.0.0 connectport=8000 connectaddress=172.23.166.174
```

#### 手动配置步骤

1. **在Windows PowerShell中以管理员身份运行:**
   ```powershell
   # 转发前端端口
   netsh interface portproxy add v4tov4 listenport=3000 listenaddress=0.0.0.0 connectport=3000 connectaddress=WSL_IP
   
   # 转发后端端口  
   netsh interface portproxy add v4tov4 listenport=8000 listenaddress=0.0.0.0 connectport=8000 connectaddress=WSL_IP
   ```

2. **检查Windows防火墙设置**，确保端口3000和8000被允许

3. **访问服务:**
   - 本地访问: http://localhost:3000
   - 网络访问: http://YOUR_WINDOWS_IP:3000 (如: http://192.168.18.109:3000)

#### 移除端口转发
```powershell
netsh interface portproxy delete v4tov4 listenport=3000 listenaddress=0.0.0.0
netsh interface portproxy delete v4tov4 listenport=8000 listenaddress=0.0.0.0
```

#### 查看现有端口转发规则
```powershell
netsh interface portproxy show all
```

### 手动启动

1. **启动Redis**
```bash
redis-server
```

2. **启动Celery Worker**
```bash
cd paper2code-service/backend
celery -A tasks worker --loglevel=info
```

3. **启动后端API**
```bash
cd paper2code-service/backend
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

4. **启动前端**
```bash
cd paper2code-service/frontend
npm start
```

### 运行测试

```bash
cd paper2code-service
./test.sh
```

### 停止服务

```bash
cd paper2code-service
./stop.sh
```

### 手动终止所有服务进程

如果需要强制终止所有服务进程：

```bash
# 终止所有Paper2Code相关进程（推荐）
pkill -f "uvicorn.*main:app"        # 停止FastAPI后端
pkill -f "celery.*tasks.*worker"    # 停止所有Celery工作进程
pkill -f "react-scripts.*start"     # 停止React前端
pkill -f "npm.*start"              # 停止npm进程

# 或者一条命令终止所有
pkill -f "uvicorn\|celery\|react-scripts\|npm.*start"

# 强制终止（如果上述方法无效）
pkill -9 -f "uvicorn.*main:app"
pkill -9 -f "celery.*tasks.*worker"
pkill -9 -f "react-scripts.*start"
pkill -9 -f "npm.*start"

# 释放占用的端口（如果进程无法正常终止）
fuser -k 3000/tcp  # 终止占用3000端口的进程
fuser -k 8000/tcp  # 终止占用8000端口的进程

# 检查是否还有残留进程
ps aux | grep -E "(uvicorn|celery|react-scripts|npm.*start)" | grep -v grep
```

**注意**: 使用 `-9` 参数会强制终止进程，可能导致数据丢失。建议先尝试不带 `-9` 的命令。

## 项目结构

```
paper2code-service/
├── backend/
│   ├── main.py          # FastAPI主应用
│   ├── database.py      # 数据库模型和配置
│   ├── tasks.py         # Celery任务定义
│   └── requirements.txt # Python依赖
├── frontend/
│   ├── src/
│   │   ├── App.js      # React主组件
│   │   └── App.css     # 样式文件
│   └── package.json    # Node依赖
├── storage/
│   ├── papers/         # 上传的PDF文件
│   └── codes/          # 生成的代码文件
├── start.sh            # 启动脚本
├── stop.sh             # 停止脚本
└── test.sh             # 测试脚本
```

## API接口

### 上传论文
- **POST** `/api/upload`
- 支持多文件上传

### 获取论文列表
- **GET** `/api/papers`
- 参数: `status`, `search`, `skip`, `limit`

### 获取论文详情
- **GET** `/api/paper/{paper_id}`

### 获取代码文件
- **GET** `/api/paper/{paper_id}/code/{file_path}`

### 下载原始论文
- **GET** `/api/paper/{paper_id}/download`

### 下载生成代码
- **GET** `/api/paper/{paper_id}/download-code`

### 获取统计信息
- **GET** `/api/stats`

## Claude 集成

本系统使用Claude Code CLI（命令行工具）通过子进程调用生成代码实现。

### 工作原理

系统通过subprocess调用Claude CLI命令（`claude -p`）来处理论文并生成代码实现。为避免bash转义问题，prompt内容会先保存到临时文件，然后通过`@filename`语法传递给Claude。

### 配置步骤

1. **安装Claude CLI**
   ```bash
   pip install anthropic
   # 确保 'claude' 命令在PATH中可用
   claude --version  # 验证安装
   ```

2. **设置环境变量**
   在 `backend/.env` 文件中设置：
   ```
   ANTHROPIC_API_KEY=your-actual-api-key-here
   ANTHROPIC_BASE_URL=https://api.anthropic.com  # 或其他API端点
   ```

3. **安装后端依赖**
   ```bash
   cd backend
   pip install -r requirements.txt
   ```

### 实现特性

- **CLI子进程调用**: 使用 `claude -p @prompt_file.txt` 命令
- **智能文件夹检测**: 自动检测Claude Code生成的文件夹
- **完整文件解析**: 递归解析所有生成的文件，保持目录结构
- **Fallback控制**: 可配置的fallback机制，默认禁用
- **生成的文件包括**：
  - `main_model.py`: 核心模型实现
  - `module_test.py`: 模块单元测试
  - `train.py`: 训练脚本
  - `simple_training_test.py`: 简单训练测试
  - `simple_inference_test.py`: 推理演示
  - `TRAINING_RESULTS.md`: 实验结果分析
  - `requirements.txt`: 依赖列表
  - `README.md`: 项目文档

### 工作流程

1. 用户上传PDF论文
2. 系统将prompt保存到临时文件（避免bash转义问题）
3. 调用 `claude -p @prompt_file.txt` 处理论文
4. Claude Code创建新文件夹并生成完整实现
5. 系统检测新创建的文件夹
6. 解析并复制文件到标准存储位置：`storage/codes/paper_{id}_{folder_name}/`

### 文件夹检测策略

系统使用以下策略检测Claude Code生成的文件夹：
- 时间戳检测：查找子进程启动后创建的文件夹
- 命名模式匹配：`ModelName_YYYYMMDD` 等格式
- 最新优先：多个候选时选择最新创建的文件夹

### Fallback机制控制

系统支持可配置的fallback机制：

- **默认行为**: Fallback机制默认**禁用**，Claude CLI失败时任务直接标记为FAILED
- **启用Fallback**: 设置 `ENABLE_FALLBACK=true` 可启用fallback到模拟实现
- **生产建议**: 生产环境建议禁用fallback，确保只使用真实的Claude Code生成

```bash
# 禁用fallback（默认，推荐生产环境）
export ENABLE_FALLBACK=false
./start.sh

# 启用fallback（测试环境）
export ENABLE_FALLBACK=true  
./start.sh
```

**注意**: 启用fallback时，如果Claude CLI调用失败，系统会生成模拟代码文件作为降级处理。

### 测试集成

```bash
# 测试完整的子进程集成（需要Claude CLI）
cd backend
python test_subprocess_integration.py

# 测试集成结构（不需要Claude CLI）
cd backend
python test_integration_simple.py

# 测试API集成
cd backend
python test_claude_integration.py
```

### 调试和日志

当使用Claude Code CLI子进程时，系统会自动记录详细的执行日志：

#### 日志位置
- **日志目录**: `/root/Paper2Code/logs/claude_subprocess/`
- **日志文件命名**: `claude_[paper_name]_[timestamp].log`
- **最新运行摘要**: `logs/claude_subprocess/latest_run_summary.txt`
- **临时prompt文件**: `logs/claude_subprocess/prompt_[timestamp].txt`

#### 日志内容
每个日志文件包含：
- 执行时间戳
- 使用的论文路径
- 工作目录
- 环境变量（API密钥、Base URL等）
- 执行的完整命令（`claude -p @prompt_file.txt ...`）
- 返回码（0表示成功）
- 完整的STDOUT输出
- 完整的STDERR输出（错误信息）

#### 查看日志
```bash
# 查看最新运行摘要
cat logs/claude_subprocess/latest_run_summary.txt

# 查看具体日志文件
ls -la logs/claude_subprocess/
cat logs/claude_subprocess/claude_[paper_name]_*.log

# 查看错误信息
grep -A 10 "STDERR" logs/claude_subprocess/*.log
```

#### 常见错误排查
1. **返回码1**: 通常是API密钥无效或Claude CLI未正确安装
2. **返回码2**: bash语法错误（已通过使用文件输入解决）
3. **超时错误**: 论文太长或模型太复杂，可调整timeout参数（默认30分钟）
4. **找不到文件夹**: 检查Claude Code是否成功创建了实现文件夹

#### Prompt文件方法
为避免bash转义问题，系统采用以下策略：
1. 将完整prompt保存到临时文件
2. 使用 `claude -p @filename` 语法让Claude从文件读取prompt
3. 执行完成后自动清理临时文件
4. 这避免了特殊字符（括号、引号等）导致的bash语法错误

详细的集成文档请参见 [CLAUDE_INTEGRATION_README.md](CLAUDE_INTEGRATION_README.md)

## 队列管理和并发控制

本系统支持并发控制和队列管理，确保系统资源的合理使用。

### 并发限制配置

```bash
# 设置最大并发处理数量（默认: 2）
export MAX_CONCURRENT_PROCESSING=3

# 启动服务
./start.sh
```

### 工作原理

- **Redis分布式锁**: 使用Redis计数器控制跨多个Celery进程的并发数
- **自动排队**: 超过并发限制的任务自动进入PENDING状态
- **智能调度**: 任务完成后自动提升队列中的下一个任务
- **FIFO队列**: 按上传时间顺序处理任务

### 队列状态说明

- **PENDING**: 等待处理（队列中）
- **PROCESSING**: 正在处理
- **COMPLETED**: 处理完成
- **FAILED**: 处理失败

### 维护和故障排除

#### 1. 检查队列状态
```bash
# 检查Redis并发计数
redis-cli get processing_count

# 检查数据库中任务状态
sqlite3 backend/paper2code.db "SELECT id, filename, status FROM papers ORDER BY upload_time;"
```

#### 2. 修复队列同步问题
如果发现Redis计数与实际处理任务不匹配：

```bash
# 方法1: 重置Redis计数器
redis-cli set processing_count 0

# 方法2: 运行队列修复脚本
cd backend
python3 -c "
from database import SessionLocal, Paper, TaskStatus
from tasks import promote_pending_tasks
import redis

# 检查实际处理中的任务数
db = SessionLocal()
actual_processing = db.query(Paper).filter(Paper.status == TaskStatus.PROCESSING).count()
print(f'实际处理中任务: {actual_processing}')

# 重置Redis计数
redis_client = redis.Redis(host='localhost', port=6379, db=0)
redis_client.set('processing_count', actual_processing)
print(f'Redis计数重置为: {actual_processing}')

# 尝试提升队列中的任务
result = promote_pending_tasks()
print(f'提升队列任务结果: {result}')

db.close()
"
```

#### 3. 手动提升队列任务
```bash
# 手动提升一个PENDING任务到PROCESSING
cd backend
python3 -c "from tasks import promote_pending_tasks; print('结果:', promote_pending_tasks())"
```

#### 4. 清理僵尸任务
如果任务长时间停留在PROCESSING状态：

```bash
# 查找长时间处理的任务
sqlite3 backend/paper2code.db "
SELECT id, filename, status, 
       datetime(upload_time, 'localtime') as upload_time
FROM papers 
WHERE status = 'PROCESSING' 
  AND datetime('now') > datetime(upload_time, '+1 hour')
ORDER BY upload_time;
"

# 手动重置超时任务为PENDING（谨慎使用）
sqlite3 backend/paper2code.db "
UPDATE papers 
SET status = 'PENDING' 
WHERE status = 'PROCESSING' 
  AND datetime('now') > datetime(upload_time, '+1 hour');
"
```

### 性能调优

#### 调整Celery Worker数量
```bash
# 启动多个worker进程
celery -A tasks worker --loglevel=info --concurrency=4

# 或设置环境变量
export CELERY_WORKER_CONCURRENCY=4
./start.sh
```

#### 监控系统资源
```bash
# 监控Celery状态
celery -A tasks status

# 监控Redis内存使用
redis-cli info memory

# 检查系统资源
top -p $(pgrep -f celery)
```

## 代码映射和唯一性

### 问题说明
每个论文处理都会生成唯一的标识符（postfix），确保生成的代码文件夹能正确映射到对应的论文。

### 唯一标识符格式
- **格式**: `{hash8}_{timestamp}`
- **示例**: `a1b2c3d4_20250825_143052`
- **组成**:
  - `hash8`: 基于论文文件名+ID的MD5哈希前8位
  - `timestamp`: 生成时间戳（YYYYMMDD_HHMMSS）

### 文件夹命名规则
生成的代码文件夹遵循以下命名规则：
- **模式**: `{ModelAbbr}_{postfix}`
- **示例**: `ALSP_a1b2c3d4_20250825_143052`
- **存储路径**: `storage/codes/paper_{id}_{ModelAbbr}_{postfix}/`

### 故障排除
如果发现多个论文映射到同一代码文件夹：

```bash
# 检查重复映射
sqlite3 backend/paper2code.db "
SELECT code_path, COUNT(*) as count, GROUP_CONCAT(filename) as papers
FROM papers 
WHERE code_path IS NOT NULL 
GROUP BY code_path 
HAVING count > 1;
"

# 查看文件夹中的postfix
ls -la storage/codes/ | grep -E "_[a-f0-9]{8}_[0-9]{8}_[0-9]{6}"
```

## 注意事项

1. 默认使用SQLite数据库，生产环境建议使用PostgreSQL或MySQL
2. 确保有足够的磁盘空间存储上传的PDF和生成的代码
3. Celery worker数量可根据需求调整
4. 前端默认连接 `http://localhost:8000`，部署时需修改API地址
5. **重要**: 定期检查Redis和数据库状态同步，避免队列卡死
6. 建议设置Redis持久化，防止重启后计数器丢失
7. **Git管理**: Claude Code可能会克隆外部仓库，创建嵌套的`.git`目录。使用以下命令清理：
   ```bash
   # 删除所有嵌套的.git目录（保留主仓库的.git）
   find backend -name ".git" -type d -exec rm -rf {} + 2>/dev/null
   ```

## License

MIT