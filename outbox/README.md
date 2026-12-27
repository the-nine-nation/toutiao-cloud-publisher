# 人工文章文件夹

一篇文章放入 outbox/YYYY-MM-DD-主题/，article.md 第一段 # 标题，正文图片用独立 Markdown 相对引用 ![说明](asset/01.png)，图片与封面一并放在同级 asset/。

仅作者本人最后新增 publish.ready.json 才授权当日北京时间21:00的自动发布（示例位于 examples/human-article）。直到确认正式发布功能已验收启用前，只上传 article.md 和 asset/，不要加真实 ready 标记。不能由自动化写稿任务或助手替作者创建发布标记。
