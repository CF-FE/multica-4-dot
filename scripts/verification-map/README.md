# Multica 协作验证地图

## 查看地图

用浏览器打开本地[验证地图](../../docs/share-doc/v2/verification-map.html) 即可查看。在 GitHub 查看时可先下载该 HTML。macOS 上可从仓库根目录打开页面。

```sh
open docs/share-doc/v2/verification-map.html
```

先看页首的证据截止时间和实现版本，再选一个任务环节，沿同一列比较组件回归、历史回放、生产验收和自然观察。地图可离线查看，公开测试可点击查阅。内部回执链接保留在本目录的证据文件中，仅供有权限的维护者核验。

## 更新证据并重新生成

1. 打开 [evidence.json](evidence.json)，在 `sources` 复用或添加来源 ID。值为 `["链接文字", "原件 URL"]`。测试链接指向已核的提交，业务链接指向具体回执。只有可对外分享的格内链接才加入 `public_sources`，其他来源只显示内部回执提示。标题和说明也须适合分享。
2. 找到对应的 `rows[].cells[]`，更新 `title`（结论）、`detail`（观测范围）、`source`（来源 ID）和 `status`。可用状态为「已验证」「历史实测」「回放推断」「单例观察」「待取证」。例如，一次真实交接耗时 40 秒，应记为「单例观察」；要写节省了多少时间，还需同条件对照。
3. 更新 `cutoff` 为这批证据的实际截止时间。实现版本变化时同步更新 `revision` 和 `revision_url`。新增任务环节时，在 `columns` 和每行 `cells` 的相同位置各补一项。

更新证据或模板后，从仓库根目录手动生成页面。

```sh
sh scripts/verification-map/build.sh
```

[build.py](build.py) 只用 Python 3 标准库，将数据和[页面模板](page.html.in)写为 `docs/share-doc/v2/verification-map.html`。刷新浏览器，核对改过的格子并点开来源。手工修改生成页会在下次构建时被覆盖。

需要同步到远端时，将生成的 HTML 与对应的源文件改动一起提交、推送。

## 设计依据

[Squad 公开源码](https://github.com/kejun/squad-verification-map/blob/679d4dc355bb324366b6b5d091b0201e0aa1aeff/index.html) 将七个任务环节与五个验证层交叉排列，在 SVG 格内写明覆盖范围并链接代码、CI 或工单。参考其证据组织方式，本页采用语义化 HTML 表格与响应式 CSS，首版展示 ADR-009 的四个环节、四类证据。两者分别维护自己的分类、快照与原件链接。
