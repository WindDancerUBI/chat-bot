# E2B 模板与运行时使用手册

> 当前项目默认方案：**不依赖自定义 E2B 模板**。  
> 本文档仅作为“后续性能优化时可选启用”的补充说明，用于需要预装依赖、降低冷启动时间的场景。

## 1. 这份模板解决什么问题

如果未来重新引入 [e2b.Dockerfile](/Users/winddancer/Documents/Python/agent-study/chat-bot/e2b.Dockerfile)，它的作用是构建 E2B 自定义模板。

它的目标不是本地 Docker 运行，而是给 E2B 生成一个可重复使用的沙箱基础环境。当前模板已经预装了以下内容：

- `uv`：用于安装和切换 Python 版本、创建虚拟环境
- `nvm`：用于安装和切换 Node.js 版本
- `pnpm`：前端依赖安装工具
- 常用 Python 包：`pandas`、`numpy`、`matplotlib`、`seaborn`、`requests`、`beautifulsoup4`、`pillow`
- 一个预热好的 Next.js 模板目录：`/template`

这样做的好处是：后续每次创建新的 E2B sandbox，都不需要重新手工安装 `uv`、`nvm`、`Node.js` 和常用依赖。

但在当前默认方案下，这些能力由沙箱运行时在任务执行阶段按需安装与切换，不强制依赖模板。

---

## 2. 模板中已经包含的运行时能力

### 2.1 Python 运行时

- 镜像内已经安装 `uv`
- 可以通过 `uv python install <version>` 安装指定 Python 版本
- 可以通过 `uv venv --python <version> .venv` 为当前项目创建虚拟环境

### 2.2 Node.js 运行时

- 镜像内已经安装 `nvm`
- 默认安装并启用了 Node.js 18
- 可以通过 `nvm install <version>` / `nvm use <version>` 切换 Node 版本

### 2.3 Shell 自动初始化

模板会在登录 shell 中自动加载 `nvm`。

项目中的 [app/sandbox/e2b_client.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py) 还会在每次 `run_shell()` 前额外执行以下初始化：

- 自动加载 `nvm`
- 如果当前目录存在 `.nvmrc`，自动执行 `nvm use`
- 如果当前目录存在 `.venv/bin/activate`，自动激活 `.venv`

因此，`run_shell()` 会自动继承当前项目目录下的 Node 和 Python 版本设置。

---

## 3. 如何构建并启用这个模板

### 3.1 准备工作

需要先准备：

- E2B 账号
- E2B API Key
- 本地可用的 E2B CLI

如果终端提示 `e2b: command not found`，说明本机还没有安装 E2B CLI。可用以下任一方式安装：

```bash
brew install e2b
```

或：

```bash
npm i -g @e2b/cli
```

安装完成后先验证：

```bash
e2b --help
```

如果启用自定义模板，项目配置文件里至少需要有以下变量：

```env
E2B_API_KEY=e2b_xxx
E2B_TEMPLATE_ID=base
```

其中：

- `E2B_API_KEY` 用于服务端创建和连接沙箱
- `E2B_TEMPLATE_ID` 仅在启用自定义模板时才需要配置

对应代码位置在 [app/lib/config/settings.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/lib/config/settings.py) 和 [app/sandbox/e2b_client.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py)。

### 3.2 构建模板

在构建模板前，需要先登录 E2B CLI：

```bash
e2b auth login
```

可以用下面的命令确认是否已登录：

```bash
e2b auth info
```

已登录后，在项目根目录执行 E2B CLI 的模板构建命令。

基础命令是：

```bash
e2b template build
```

如果你希望显式指定模板名，推荐这样执行：

```bash
e2b template build --name chat-bot-sandbox
```

如果你的 E2B CLI 版本要求额外参数，请以本机帮助信息为准：

```bash
e2b template build --help
```

当前 CLI 帮助说明：

- 默认会读取项目根目录下的 `e2b.Dockerfile`
- 首次构建会创建 `e2b.toml`
- 模板名既可以由 CLI 自动生成，也可以通过 `--name` 显式指定

构建成功后，记录最终生成的模板名或模板标识，并写回项目配置。

### 3.3 在项目中启用模板（可选）

只有在重新启用模板化创建流程时，才需要把最终可用于创建 sandbox 的模板名或模板标识写入 [.env.dev](/Users/winddancer/Documents/Python/agent-study/chat-bot/.env.dev) 的 `E2B_TEMPLATE_ID`，例如：

```env
E2B_TEMPLATE_ID=tmpl_xxxxxxxxx
```

随后，若代码层重新接入模板参数，[SandboxClient.create()](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py#L35) 才会用这个模板创建沙箱：

```python
sandbox = await AsyncSandbox.create(
    api_key=cls._get_api_key(),
    template=settings.e2b_template_id,
    timeout=settings.e2b_sandbox_timeout if timeout is None else timeout,
)
```

注意：

- 只对“新创建”的 sandbox 生效
- 已存在的 sandbox 不会自动切换到新模板
- 修改了 [e2b.Dockerfile](/Users/winddancer/Documents/Python/agent-study/chat-bot/e2b.Dockerfile) 后，需要重新 build 并更新 `E2B_TEMPLATE_ID`
- 若项目继续采用“运行时按需安装 uv / nvm”的默认方案，可忽略本节全部内容

---

## 4. 代码中如何使用这个模板

### 4.1 创建 sandbox

项目入口方法：

- [app/sandbox/e2b_client.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py) 中的 `SandboxClient.create()`
- [app/sandbox/e2b_client.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py) 中的 `SandboxClient.connect()`

示例：

```python
from app.sandbox import SandboxClient

sandbox = await SandboxClient.create()
print(sandbox.sandbox_id)
```

### 4.2 查看当前运行时版本

```python
versions = await sandbox.get_runtime_versions()
print(versions["stdout"])
```

它会输出当前 shell 可见的：

- `node -v`
- `npm -v`
- `uv --version`
- `python --version`

---

## 5. 如何切换 Node.js 和 Python 版本

### 5.1 切换 Node.js 版本

使用 [app/sandbox/e2b_client.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py) 中的 `use_node_version()`：

```python
await sandbox.use_node_version("20")
```

这个方法会在当前工作目录执行以下逻辑：

1. 写入 `.nvmrc`
2. `nvm install <version>`
3. `nvm use <version>`
4. 输出当前 `node -v` 和 `npm -v`

因此，切换结果会和当前目录绑定。

后续只要在同一目录下调用 `run_shell()`，它会自动读取 `.nvmrc` 并切到对应 Node 版本。

### 5.2 切换 Python 版本

使用 [app/sandbox/e2b_client.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py) 中的 `use_python_version()`：

```python
await sandbox.use_python_version("3.12")
```

这个方法会执行：

1. `uv python install <version>`
2. `uv venv --python <version> .venv`
3. 输出 `.venv/bin/python --version`

这意味着：

- Python 版本切换不是全局替换系统 Python
- 而是在当前工作目录创建一个对应版本的 `.venv`

后续在同一目录下调用 `run_shell()` 时，会自动激活 `.venv`。

### 5.3 组合使用示例

```python
await sandbox.use_node_version("20")
await sandbox.use_python_version("3.12")

result = await sandbox.run_shell(
    "node -v && npm -v && python --version && which python"
)
print(result["stdout"])
```

---

## 6. `run_shell()` 和 `run_python()` 的区别

这是当前实现里最容易误解的地方。

### 6.1 `run_shell()`

`run_shell()` 会自动：

- 加载 `nvm`
- 应用 `.nvmrc`
- 激活 `.venv`

所以它适合执行：

- `node`
- `npm`
- `pnpm`
- `python`
- `uv`
- 依赖安装
- 构建命令
- 启动 Web 服务

### 6.2 `run_python()`

`run_python()` 使用的是 E2B 自带的 code interpreter / Jupyter 内核：

```python
result = await sandbox.run_python("print('hello')")
```

它的特点是：

- 适合交互式 Python 代码执行
- 可以返回图表、表格等富结果
- **不会自动使用 `.venv` 里的 Python**

因此如果你切换了 Python 版本并希望严格使用该版本运行代码，应该优先使用：

```python
await sandbox.use_python_version("3.12")
await sandbox.run_shell("python your_script.py")
```

而不是直接依赖 `run_python()`。

---

## 7. 如何使用预热好的 Next.js 模板

模板构建完成后，镜像内已经有 `/template` 目录，但它不会自动复制到工作目录。

如果你要在 sandbox 中基于这份模板启动前端项目，通常可以这样做：

```python
await sandbox.run_shell("cp -R /template /home/user/app", use_project_runtime=False)
await sandbox.use_node_version("20", cwd="/home/user/app")

result = await sandbox.run_shell(
    "pnpm install && pnpm dev --hostname 0.0.0.0 --port 3000",
    cwd="/home/user/app",
    background=True,
)

url = await sandbox.start_preview_server(port=3000)
print(url)
```

推荐流程：

1. 把 `/template` 复制到工作目录
2. 在项目目录执行 `use_node_version()`
3. 安装依赖并启动 dev server
4. 调用 `start_preview_server()` 获取预览 URL

---

## 8. 常见问题

### 8.1 为什么切换了 Python 版本，但 `run_python()` 没变化

因为 `run_python()` 走的是 E2B 的 Jupyter 内核，不是 `.venv/bin/python`。

如果你要严格使用 `uv` 创建的环境，请改用 `run_shell("python ...")`。

### 8.2 为什么修改了 [e2b.Dockerfile](/Users/winddancer/Documents/Python/agent-study/chat-bot/e2b.Dockerfile) 但 sandbox 里没有变化

因为模板变更不会自动作用到旧模板或旧 sandbox。

需要重新执行模板构建，然后把新的模板 ID 写回 [.env.dev](/Users/winddancer/Documents/Python/agent-study/chat-bot/.env.dev)。

### 8.3 为什么 `run_shell()` 能识别 `.nvmrc` 和 `.venv`

因为 [app/sandbox/e2b_client.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py) 里的 `_prepare_shell_command()` 会在每次命令执行前自动注入 shell bootstrap。

### 8.4 什么时候要设置 `use_project_runtime=False`

在以下场景可以关闭自动运行时注入：

- 你想执行原始系统环境命令
- 你要复制 `/template` 到新目录
- 你不希望当前目录的 `.nvmrc` 或 `.venv` 干扰命令

示例：

```python
await sandbox.run_shell(
    "cp -R /template /home/user/app",
    use_project_runtime=False,
)
```

---

## 9. 推荐调用顺序

### 9.1 Web 项目任务

```python
sandbox = await SandboxClient.create()
await sandbox.run_shell("cp -R /template /home/user/app", use_project_runtime=False)
await sandbox.use_node_version("20", cwd="/home/user/app")
await sandbox.run_shell("pnpm install", cwd="/home/user/app")
await sandbox.run_shell(
    "pnpm dev --hostname 0.0.0.0 --port 3000",
    cwd="/home/user/app",
    background=True,
)
url = await sandbox.start_preview_server(port=3000)
```

### 9.2 Python 项目任务

```python
sandbox = await SandboxClient.create()
await sandbox.use_python_version("3.12", cwd="/home/user/project")
await sandbox.run_shell("python -c 'import sys; print(sys.version)'", cwd="/home/user/project")
```

---

## 10. 当前实现边界

当前项目已经支持：

- 模板层安装 `uv`、`nvm`、`pnpm`
- 运行时切换 Node 版本
- 运行时切换 Python 版本并创建 `.venv`
- `run_shell()` 自动继承当前目录的 `.nvmrc` 和 `.venv`

当前项目还没有自动完成：

- 自动把 `/template` 复制到工作目录
- 自动根据任务类型选择 Node/Python 版本
- `run_python()` 使用 `.venv` 中的 Python

这些能力如果后续需要，可以继续在 [app/sandbox/e2b_client.py](/Users/winddancer/Documents/Python/agent-study/chat-bot/app/sandbox/e2b_client.py) 和 LangGraph 工具层补齐。