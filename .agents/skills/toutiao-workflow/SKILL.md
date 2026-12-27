---
name: toutiao-workflow
description: Validate and organize a human-authored Toutiao Markdown article bundle. Never write articles automatically or approve publication for the owner.
---
# 人工稿件发布工作流

作者本人写 article.md，把封面及内文图片放在同级 asset/ 目录。一个作品一个 outbox/YYYY-MM-DD-主题/ 文件夹。图片使用独立 Markdown 相对引用，正文按原顺序插图。README 定义格式和 publish.ready.json（作者本人最后新增的明确发布授权）。GitHub Actions 每晚北京时间21:00读取当天唯一已标记稿件，上传不立即触发发布。不自动搜索或写作，不创建发布标记，不开启发布开关，不管理外部发布。本人真正原创、符合首发且保证72小时独家的作品才可声明相应权益；AI生成内容不能冒充人工原创，必须如实标识。可按用户要求校验稿件及版面，不擅自更改作者正文。
