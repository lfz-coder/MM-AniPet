# 如何导入外部 Skill —— 从下载到可用

本指南告诉你如何把从网上下载的 Skill（zip / git clone / 社区分享）接入 AniPet 项目。

---

## 一、Skill 的标准目录结构

AniPet 兼容 Claude Code / Superpowers 的 SKILL.md 标准，要求每个 Skill 如下布局：

```
<skill-name>/                   # kebab-case，必须和 SKILL.md 头部 name 字段一致
├── SKILL.md                    # 【强制】YAML frontmatter + Markdown 正文
├── scripts/                    # ⭕ 可选：可执行脚本（.py / .sh / .ps1）
├── references/                 # ⭕ 可选：参考规则文档
├── assets/                     # ⭕ 可选：模板、静态资源
├── examples/                   # ⭕ 可选：示例输入输出
└── templates/                  # ⭕ 可选：模板文件
```

---

## 二、导入流程（3 步）

### 第 1 步：找到真正的 Skill 目录

下载的 zip 通常有多层嵌套，真正的 Skill 目录特征是 **里面有 `SKILL.md` 文件**。

```
错误的做法：                             正确的做法：
                                          
下载 zip → 解压                           下载 zip → 解压
  ↓                                        ↓
❌ 整个解压目录扔进 .agents/skills/        ✅ 找到有 SKILL.md 的那一层
  ↓                                        ↓
❌ 路径变成 .../xxx-master/xxx-master/     ✅ 只复制 skill-name/ 目录本身
```

**实用操作**：

```bash
# 下载并解压后，找到 SKILL.md 所在的目录
find ./下载目录 -name "SKILL.md"

# 输出示例:
# ./planning-with-files-master/planning-with-files-master/.agents/skills/planning-with-files/SKILL.md
#                                                                  ↑↑↑ 这一层就是 Skill 目录

# 复制的是 planning-with-files/ 这个目录本身
cp -r "下载目录/.../planning-with-files" ".agents/skills/planning-with-files"
```

### 第 2 步：微调目录结构

下载的 Skill 可能存在以下两种需要调整的情况：

**情况 A：资源文件平铺在根目录**

> 部分社区 Skill 把 `examples.md`、`reference.md` 等文件**直接放在 Skill 根目录**下，
> 而不是放在 `examples/`、`references/` 子目录里。AniPet 的 L3 资源发现只扫描子目录。

```
调整前：                                调整后：
planning-with-files/                   planning-with-files/
├── SKILL.md                           ├── SKILL.md
├── examples.md        ← 平铺          ├── examples/
├── reference.md       ← 平铺          │   └── examples.md
└── scripts/                           ├── references/
    └── ...                            │   └── reference.md
                                       └── scripts/
                                           └── ...
```

```bash
# 修复命令
mkdir -p .agents/skills/<skill-name>/examples
mkdir -p .agents/skills/<skill-name>/references
mv .agents/skills/<skill-name>/examples.md .agents/skills/<skill-name>/examples/
mv .agents/skills/<skill-name>/reference.md .agents/skills/<skill-name>/references/
```

**情况 B：目录名与 SKILL.md 内的 name 不一致**

```
# 查看 frontmatter 中的 name
head -5 .agents/skills/<目录名>/SKILL.md

# 如果目录名 ≠ name 字段 → 重命名目录
mv .agents/skills/<旧目录名> .agents/skills/<正确的name>
```

### 第 3 步：验证导入成功

```bash
cd agent
python -c "
from pathlib import Path
import sys; sys.path.insert(0, 'src')
from src.agent.skills.loader import SkillLoader

loader = SkillLoader(skills_dir=Path('.agents/skills'))

# L1 验证
metas = loader.load_metas()
names = [m.name for m in metas]
print('已发现技能:', names)

# L2 验证（以 planning-with-files 为例）
body = loader.load_body('<你的skill名称>')
if body:
    print(f'✅ L2 正文已加载: {len(body.body)} 字符')
else:
    print('❌ L2 加载失败')

# L3 验证
resources = loader.list_l3_resources('<你的skill名称>')
for cat, files in resources.items():
    print(f'  {cat}/: {len(files)} 个文件')
"
```

---

## 三、兼容性检查清单

| 检查项 | 通过条件 | 说明 |
|---|---|---|
| `SKILL.md` 存在 | 文件在 skill 根目录 | **强制**，否则无法被发现 |
| `name` 字段一致 | 目录名 == frontmatter 中 `name` | 不一致会导致 `use_skill` 找不到 |
| `description` 字段 | frontmatter 中有值 | L1 注入依赖此字段 |
| 资源在子目录 | `examples.md` 应在 `examples/` 下 | 平铺文件不会被 L3 发现 |
| **hooks 不生效** | frontmatter 中的 `hooks` 字段会被忽略 | AniPet 没有 hook 系统，技能主体指令仍然有效 |
| 脚本路径变量 | 脚本中 `${CLAUDE_*}` 变量需改为绝对/相对路径 | AniPet 不会设置 Claude Code 环境变量 |

---

## 四、常见问题

### Q：SKILL.md 的 frontmatter 里有 `hooks` 字段，会影响吗？

不会。AniPet 的 `SkillLoader` 只解析 `name` 和 `description` 两个字段，其余 frontmatter 字段（`hooks`、`allowed-tools`、`metadata` 等）会被安全忽略。但是 SKILL.md 正文中的 hooks 相关指令（如 `SKILL_DIR="${CLAUDE_PLUGIN_ROOT}"`）模型会读到，执行相关脚本时可能因路径不对而失败。

### Q：`.agents/skills/` 和 `.claude/skills/` 有什么区别？

- `.agents/skills/` — AniPet 项目使用的 Skill 目录
- `.claude/skills/` — Claude Code 项目使用的 Skill 目录

两者互不影响。如果需要同一个 Skill 两边都用，分别放一份。

### Q：Skill 放进去后需要重启吗？

不需要。调用 `reload_skills()` 或 `reload_mcp_tools` 工具会热重载。

### Q：最多能放多少个 Skill？

无硬性限制。每个 Skill 的 L1 开销约 100 token，建议保持在 30 个以内。
