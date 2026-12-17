# KBot Notes V9 在老师 Ubuntu VM 上的更新步骤

适用于已部署 V4（f36428c）或 V9（c560c1e），并使用仓库根目录 docker-compose.yml 的 Ubuntu VM。每段单独执行，任一步失败就停下。请使用同一 Bash 终端，记录原提交和新提交。

正式网站使用 MySQL。学生 Ask Notes 默认请求知识服务的 V9 选页，使用本地 BGE 和 BM25。Coze 另行决定是否生成解释。服务器上的 Retrieval lab 默认关闭。启用后只有指定的学生端测试账号可以展开面板、批量导入、重跑、标注和导出自己的记录。老师可以使用专门的学生端测试账号。不会迁移 Windows 本地实验记录。不要在正式容器中运行 run_notes_windows.py。

## 1. 核对线上目录和当前版本

在老师的 Ubuntu VM 中用部署账号打开 Bash，以下操作使用同一个终端。

```bash
cd /home/vboxuser/KBot_v81_Core_Home
pwd
git branch --show-current
git status --short
git rev-parse HEAD
git lfs version
sudo docker compose version
sudo docker compose ps -a
df -h . /var/lib/docker
free -h
git fetch origin main
target=$(git rev-parse FETCH_HEAD)
echo "$target"
git diff --stat HEAD FETCH_HEAD
```

确认位于 main，工作区干净，现有服务正常，目标提交与要部署的 GitHub main 一致。若旧版本早于 V4 或提交不符，先核对完整差异，尤其是迁移、环境变量、Compose 项目名及数据卷，再决定升级范围。不要直接清除本地改动。确认有可恢复的数据库和知识库备份或一致的 VM 快照。保留两处现有 .env、原数据卷和 Tailscale 配置。

## 2. 留存旧服务镜像并更新文件

下面为当前运行的两个镜像加上本机专用标签。保留终端打印的备份目录，回退时会用到。不会上传镜像。

```bash
save_notes_images() {
  backup=$(mktemp -d "$HOME/kbot-before-v9.XXXXXXXX") || return 1
  git rev-parse HEAD > "$backup/commit" || return 1
  printf 'services:\n' > "$backup/restore.yml"
  for svc in knowledge student; do
    cid=$(sudo docker compose ps -q "$svc") || return 1
    image=$(sudo docker inspect -f '{{.Image}}' "$cid") || return 1
    tag="kbot-local-backup-$svc:$(date +%Y%m%d%H%M%S)"
    sudo docker image tag "$image" "$tag" || return 1
    printf '  %s:\n    image: %s\n' "$svc" "$tag" >> "$backup/restore.yml"
  done
  echo "$backup"
  cat "$backup/restore.yml"
}
save_notes_images
```

确认有 knowledge 和 student 两项后，再执行下段。这里合并刚才核查的提交，避免检查后 main 又有新变化。

```bash
git merge --ff-only "$target" &&
git lfs pull &&
sudo docker compose config --quiet
```

检查模型文件。此版本应输出 OK。

```bash
app=HKU_CoLearning_KBot_Formal_v8.0.13
model="$app/models/bge-base-en-v1.5/model.safetensors"
echo "c7c1988aae201f80cf91a5dbbd5866409503b89dcaba877ca6dba7dd0a5167d7  $model" | sha256sum -c -
```

若失败，检查 Git LFS 和下载网络。正确权重为 437955512 字节。不要用示例 .env 覆盖服务器配置。

### 开启测试窗口

先在网站学生端注册或确认一个由你控制的独立测试账号。通过下面的只读查询确认账号 ID，先把 YOUR_TEST_USERNAME 换成实际用户名。只允许已有账号的正整数 ID。不要填教师账号、演示账号或尚未分配的 ID。

```bash
sudo docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot "$MYSQL_DATABASE"' <<'SQL'
SELECT id, username, role FROM users
WHERE username = 'YOUR_TEST_USERNAME' AND role IN ('student','learner');
SQL
```

确认返回的账号和 ID 无误。备份数据库和应用配置后修改应用子目录的 .env。不要将配置文件或备份提交到仓库。以下示例通过 MySQL 容器的环境变量完成备份，检查命令退出状态及文件大小。若已按组织要求做过一致的 VM 快照，可直接备份 .env 并编辑。

```bash
umask 077
sudo docker compose exec -T mysql sh -c 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -uroot --single-transaction --no-tablespaces "$MYSQL_DATABASE"' > "$backup/before-lab.sql" &&
test -s "$backup/before-lab.sql" && ls -lh "$backup/before-lab.sql"
```

```bash
cp -p "$app/.env" "$backup/app.env"
nano "$app/.env"
```

新增或更新一行，例如查询结果是 42 时填写 `NOTES_LAB_USER_IDS=42`。多名测试者可用英文逗号隔开。确认 STUDENT_SECRET_KEY 或 APP_SECRET_KEY 是服务器专用的随机密钥，且 KNOWLEDGE_READ_KEY 已设置并在两个服务间一致。不要共享或打印密钥。未配置会话密钥时学生端拒绝启用测试窗口。保存后执行 `sudo docker compose config --quiet`。

## 3. 构建并在替换前做一次推理

开启测试窗口后 student 启动时会自动创建独立的 notes_lab 表，需要建表权限。现有业务表由原有流程管理。仅构建知识服务和学生端。构建期间需要访问 Python 包源和 PyTorch CPU 下载源，旧容器继续提供服务。

```bash
sudo docker compose build knowledge student
```

构建成功后完整复制下段，直到最后单独一行的 PY。该命令使用临时容器加载模型，不发学生提问。

```bash
sudo docker compose run --rm --no-deps -T knowledge python - <<'PY'
from common.config import env, resolve_path
from student_app.notes_experiment import ExactBGE
import numpy as np
path = resolve_path(env("KNOWLEDGE_EMBEDDING_MODEL_PATH", "models/bge-base-en-v1.5"))
print("Model path", path)
v = ExactBGE(str(path)).encode(["What is spectral estimation?"])
assert v.shape == (1, 768) and np.isfinite(v).all() and np.linalg.norm(v) > 0
print("BGE OK", v.shape)
PY
```

应看到 `BGE OK (1, 768)`。默认路径是 /app/models/bge-base-en-v1.5。若环境变量覆盖了路径，检查它在容器内是否存在。V9 直接对已入库的章节文本做语义检索，不要求先开启 Chroma。原有章节有可检索文本时无需重传。

## 4. 短暂停机切换

确认 MySQL 健康、之前的 migrate 成功，且原服务运行正常后执行。先更新 knowledge，再更新 student。

```bash
sudo docker compose up -d --no-deps --no-build knowledge
sudo docker compose ps -a
```

等 knowledge 显示 healthy 后执行下一段。若一直不健康，先看日志。

```bash
sudo docker compose up -d --no-deps --no-build student
sudo docker compose ps -a
```

保留原 home-app、teacher、MySQL 和 Tailscale。不要运行 docker compose down -v。

## 5. 用真实学生路径验收

1. 打开原来的线上网址，强制刷新。确认 Home、教师端和学生端能打开，登录正常。
2. 使用测试学生账号打开 Ask Notes。选择已有文本的章节，填写知识点并提问。若有 ELEC6081 频谱估计课件，可填 Bartlett method 并问 “How does the Bartlett method reduce the variance of a spectral estimate?”。与本地同版课件可对照第 21 页。
3. 首次访问某章需要建立向量缓存，可能较慢。展开 Course coverage，确认显示 Retrieval: V9，点开来源并核对页码、原文和历史记录。也可以在浏览器开发者工具的 Network 中查看 /api/notes/ask 的响应字段 retrieval_strategy。
4. 若显示 V4-fallback，检查模型、章节是否有文本、知识服务接口及两端读取密钥是否一致。首次超时可等计算结束后再试。若未看到版本字段，核对学生容器是否已更新以及浏览器静态文件缓存。Local excerpts 表示本地摘录，仍可以使用 V9 检索。
5. 检查教师端能看到原课件，学生练习正常，原有数据仍在。普通学生不应看到 Retrieval lab。
6. 退出并重新登录获准的学生端测试账号，使新会话包含用户 ID。进入 Ask Notes，确认有 Experiment label 和可折叠的 Retrieval lab（SERVER）。回答应位于面板上方。用同一课件先导入 1 至 3 题的 JSON，source_file 要能匹配一份且仅一份已上传课件。选择 V9，使用新标签，检查候选页、标准页、实验回放和 Excel 导出。批量实验不调用 Coze。批量测试与学生共享 CPU 和模型缓存，建议避开上课高峰。
7. 服务端只保存获准账号各自的实验，普通提问仍使用原有历史表。关闭测试窗口可清空 NOTES_LAB_USER_IDS，然后依次重新创建 knowledge 和 student，命令同第 4 步。保留已保存的实验表。

```bash
sudo docker compose logs --tail=100 knowledge student
sudo docker compose stats --no-stream
```

分享日志前遮盖密钥、账号和学生内容。不要发送 .env。

## 6. 必要时恢复原镜像

适用于本次只增加独立实验表且没有其他迁移的更新。先将应用 .env 中的 NOTES_LAB_USER_IDS 恢复原值。保留新增表。保持在同一终端和部署目录。若换了终端，先将 backup 设为第 2 步打印的绝对目录。下面按旧镜像启动服务，不改动数据库。先确认 restore.yml 中两个镜像标签都存在。

```bash
cat "$backup/commit" "$backup/restore.yml"
sudo docker compose -f docker-compose.yml -f "$backup/restore.yml" config --quiet &&
sudo docker compose -f docker-compose.yml -f "$backup/restore.yml" up -d --no-deps --no-build knowledge
sudo docker compose ps -a
```

等 knowledge 恢复 healthy 后再执行。

```bash
sudo docker compose -f docker-compose.yml -f "$backup/restore.yml" up -d --no-deps --no-build student
sudo docker compose ps -a
```

再次验收网站。此时运行的是旧镜像，工作区代码仍在 V9。后续普通 compose up 可能再次切回新镜像，需先排除故障。
