# 知乎搜索 API

## 接口说明
该接口用于知乎站内内容搜索，返回与查询相关的问题、回答或文章结果。

## 接口信息

| 说明 | 值 |
| :- | :- |
| HTTP URL | https://developer.zhihu.com/api/v1/content/zhihu_search |
| HTTP Method | GET |

## 请求参数
### Header
- Authorization：`Bearer <your_access_secret>`
- X-Request-Timestamp：秒级 Unix 时间戳
- Content-Type：固定值 `application/json`

### Query

| 名称 | 类型 | 必填 | 说明 |
| :- | :- | :- | :- |
| Query | String | 是 | 查询关键词 |
| Count | Int32 | 否 | 请求数量，默认 10，最大 10 |
| SortBy | String | 否 | 格式：`字段:方向:(最小值,最大值)`。字段支持 `CommentCount`（评论数）、`VoteUpCount`（赞同数）、`EditTime`（发布时间）、`CreateTime`（创建时间）；方向支持 `asc`（升序）、`desc`（降序）、`none`（仅过滤，保留原有顺序）。不传时降序 |

- `Query` 不能为空。
- 当 `Count <= 0` 时，使用默认值 `10`；超过 `10` 时截断为 `10`。实际结果可能少于请求数量。
- `SortBy` 字段名区分大小写，方向不区分大小写；省略方向或留空时默认降序。范围可省略，包含两端边界，空边界表示不限；边界须为非负整数，且最小值不大于最大值。时间字段使用秒级 Unix 时间戳。例如：`VoteUpCount:desc` 按赞同数降序；`CommentCount:none:(10,)` 仅保留评论数不少于 10 的结果；`VoteUpCount:asc:(10,100)` 筛选赞同数 10～100 并升序排列。参数不合法时返回参数错误。

## 响应参数

Data：

| 参数名 | 类型 | 是否必返 | 描述 |
| :- | :- | :- | :- |
| HasMore | Bool | 是 | 当前实现固定返回 `false` |
| SearchHashId | String | 是 | 搜索请求标识 |
| Items | Array[Item] | 是 | 搜索结果列表 |
| EmptyReason | String | 否 | 无结果时的原因说明 |

Item：

| 参数名 | 类型 | 是否必返 | 描述 |
| :- | :- | :- | :- |
| Title | String | 是 | 内容标题 |
| Headline | String | 否 | 用户签名|
| ContentType | String | 是 | 内容类型 |
| ContentID | String | 是 | 内容标识 |
| ContentText | String | 是 | 内容摘要 |
| Url | String | 是 | 内容链接（带溯源 UTM 参数） |
| CommentCount | Int32 | 是 | 评论数 |
| VoteUpCount | Int32 | 是 | 赞同数 |
| AuthorName | String | 是 | 作者昵称 |
| AuthorAvatar | String | 是 | 作者头像 |
| AuthorBadge | String | 是 | 作者认证图标 |
| AuthorBadgeText | String | 是 | 作者认证文案 |
| EditTime | Int32 | 是 | 发布时间或更新时间戳 |
| CreateTime | Int32 | 是 | 创建时间|
| CommentInfoList | Array[CommentInfo] | 否 | 精选评论 |
| AuthorityLevel | String | 是 | 权威等级 |
| RankingScore | Float32 | 是 | 排序分数 |

CommentInfo：

| 参数名 | 类型 | 是否必返 | 描述 |
| :- | :- | :- | :- |
| Content | String | 是 | 评论内容 |

响应示例：
``` json
{
    "Code": 0,
    "Message": "success",
    "Data": {
        "HasMore": false,
        "SearchHashId": "1234567890",
        "Items": [
            {
                "Title": "RAG 评测方法综述",
                "ContentType": "Article",
                "ContentID": "123456789",
                "ContentText": "本文介绍了主流 RAG 评测框架，包括 RAGAS、TruLens ...",
                "Url": "https://zhuanlan.zhihu.com/p/123456789?utm_medium=openapi_platform&utm_source=c2f012356e63",
                "CommentCount": 15,
                "VoteUpCount": 128,
                "AuthorName": "张三",
                "AuthorAvatar": "https://picx.zhimg.com/example.jpg",
                "AuthorBadge": "",
                "AuthorBadgeText": "",
                "EditTime": 1710000000,
                "CommentInfoList": [],
                "AuthorityLevel": "2",
                "RankingScore": 0.98
            }
        ]
    }
}
```

## 错误码说明

| 错误码 | 说明 |
| - | - |
| 0 | 成功 |
| 10001 | 参数错误 |
| 20001 | 鉴权失败 |
| 30001 | 频率限制 |
| 90001 | 内部错误 |

## 代码示例
Curl 请求示例:
``` shell
curl -G 'https://developer.zhihu.com/api/v1/content/zhihu_search' \
  --data-urlencode 'Query=怎么理解rave文化' \
  -d 'Count=5' \
  -H 'Authorization: Bearer <your_access_secret>' \
  -H "X-Request-Timestamp: $(date +%s)"
```