# 迷乱奇境全服数据

Dota 2 活动「迷乱奇境」（Midway of Madness）每天的全服统计：每名英雄的胜率和出场率、常见的四人阵容、每天的局数。
网站 [迷乱奇境资料站](https://midway-of-madness-db.pages.dev/#/stats) 的「大数据」页用的就是这里的 `stats.json`。

*Daily server-wide statistics for Dota 2's Midway of Madness event: hero win rates and pick rates, four-hero line-ups, runs per day. Counted from OpenDota's public match records.*

## 数据从哪来

[OpenDota](https://www.opendota.com/) 的公开比赛表 `public_matches`，通过它的公开查询接口读取，不需要密钥。

- 只算四人一起打的局（`game_mode = 19`，一边四个人）。
- 胜率、出场率只算满 10 分钟的局。更短的局大多是中途散掉的，几乎没有通关的，而且各英雄的比例差很多，算进去会让胜率失真。
- 一天按 UTC 算，也就是北京时间早上 8 点到第二天早上 8 点。
- 公开记录里没有难度，所以所有难度合在一起。

## 文件

| 文件 | 内容 |
|---|---|
| `update.py` | 取数和统计，只用 Python 自带的库 |
| `days/<日期>.tsv` | 那一天每种四人阵容一行：英雄编号、满 1 分钟的局数、满 10 分钟的局数、其中通关的局数 |
| `days.json` | 每天的总数、每小时局数、取数时间 |
| `stats.json` | 网页读的汇总：每天和每名英雄的局数、通关数，最近 7 天打得最多和胜率最高的阵容 |
| `.github/workflows/daily.yml` | 每天自动运行两次，第二次是备用 |

## 自己跑

```
python update.py          补上还没有的日子，再重做 stats.json
python update.py --make   不联网，只重做 stats.json
```

玩家整理的非官方资料，和 Valve、OpenDota 无关。
