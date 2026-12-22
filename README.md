# 期待遇见光的源

一个 AltStore / SideStore 第三方源，由四个公开源去重合并而成：

- [AltGallery](https://github.com/bebound/AltGallery)
- Laincat 工具箱
- Kevin's GitHub Sideload Source
- [FantasyPicks](https://yescomputer.github.io/FantasyPicks/)

合并规则：按 Bundle ID 去重（同名不同 Bundle ID 的变体保留），
应用说明取各源里最完整的一份，版本取各源并集、最新版在前。

## 添加源

在 SideStore / AltStore 里添加以下任一地址：

- 直链版（IPA 直链原作者 GitHub）：
  `https://raw.githubusercontent.com/LightSB/altstore-source/main/source.json`
- 代理加速版（GitHub 链接经 gh-proxy 转发，国内下载可能更快）：
  `https://raw.githubusercontent.com/LightSB/altstore-source/main/source-proxy.json`

完整去重清单见 [清单.md](清单.md)，表格版见 [清单.csv](清单.csv)。

## 说明

- 本源只做索引，不托管、不重打包任何 IPA 文件，下载链接均指向原作者发布地址。
- 多数应用为未签名 IPA，需用自己的证书签名安装。
- 部分应用需要 JIT、App Group、VPN 配对等特殊权限，签上不等于能跑，装前看应用说明。
- 改版客户端、成人向应用也在收录范围内，使用风险自负。
- 源由 GitHub Actions 每日自动重新合并上游四源并更新。

## 本地更新

```bash
python3 merge_sources.py
```

会重新抓取四个上游源，生成 `source.json`、`source-proxy.json`、`清单.md`、`清单.csv`。
