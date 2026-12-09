# Multica 协作验证地图

## 查看地图

用浏览器打开本地 [dist/index.html](dist/index.html) 即可查看。在 GitHub 查看时可先下载该 HTML。macOS 上也可以从仓库根目录运行：

```sh
open scripts/verification-map/dist/index.html
```

先看页首的证据截止时间和实现版本，再选一个任务环节，沿同一列比较组件回归、历史回放、生产验收和自然观察。点击格内链接可查看测试或原始回执。地图可离线查看，打开 Multica 原卡需要工作区网络及相应权限。

## 更新证据并重新生成

1. 打开 [evidence.json](evidence.json)，在 `sources` 复用或添加来源 ID。值为 `["链接文字", "原件 URL"]`。测试链接指向已核的提交，业务链接指向具体回执。
2. 找到对应的 `rows[].cells[]`，更新 `title`（结论）、`detail`（观测范围）、`source`（来源 ID）和 `status`。可用状态为「已验证」「历史实测」「回放推断」「单例观察」「待取证」。例如，一次真实交接耗时 40 秒，应记为「单例观察」；要写节省了多少时间，还需同条件对照。
3. 更新 `cutoff` 为这批证据的实际截止时间。实现版本变化时同步更新 `revision` 和 `revision_url`。新增任务环节时，在 `columns` 和每行 `cells` 的相同位置各补一项。

从仓库根目录运行：

```sh
python3 scripts/verification-map/build.py
```

[build.py](build.py) 只用 Python 3 标准库，将数据和[页面模板](page.html.in)写为 `dist/index.html`。刷新浏览器，核对改过的格子并点开来源。手工修改生成页会在下次构建时被覆盖。

## 推送时生成

新克隆使用默认 Git 钩子目录时，在仓库根目录安装一次 [pre-push](pre-push)：

```sh
hook="$(git rev-parse --git-path hooks/pre-push)"
test ! -e "$hook" && install -m 755 scripts/verification-map/pre-push "$hook"
```

已有钩子时，在原钩子中调用 `python3 scripts/verification-map/build.py`。每次 push 前会按当前工作区内容生成本地页面。需要让仓库中的页面同时更新时，在提交前运行上面的构建命令，将 `dist/index.html` 与证据变更一起提交。

## 设计依据

[Squad 公开源码](https://github.com/kejun/squad-verification-map/blob/679d4dc355bb324366b6b5d091b0201e0aa1aeff/index.html) 将七个任务环节与五个验证层交叉排列，在 SVG 格内写明覆盖范围并链接代码、CI 或工单。参考其证据组织方式，本页采用语义化 HTML 表格与响应式 CSS，首版展示 ADR-009 的四个环节、四类证据。两者分别维护自己的分类、快照与原件链接。
