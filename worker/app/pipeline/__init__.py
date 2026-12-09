"""单封邮件处理流水线：mail.ingested → 解析/归属/入库 → mail.assess。

上游 `worker/app/ingest` 只负责把中心邮箱的原始邮件写入 Redis Streams；
本包负责对每一封邮件执行完整处理，是「单封邮件处理」的唯一实现位置。

数据流：
    mail.ingested（原始邮件）
        → consumer.py                 读取消息、校验、成功后 ack
        → processor.py                单封邮件处理编排（业务入口）
            → parse_inbound_mail      剥转发壳、解析 MIME（parser.py）
            → route_recipients        收件人 → 用户归属（router.py）
            → storage.py              写 emails / email_attachments
            → assessment_publisher.py 投递 mail.assess
    mail.assess（AI 研判任务）

边界：
- 不访问 IMAP：拉取由 worker/app/ingest 负责；
- 不调用 AI 模型：只投递研判任务，模型调用在 worker/app/ai；
- 不导入 server.app / back.app；
- 日志不得记录邮件正文、附件内容或授权码。

入口：python -m worker.app.pipeline（待实现）。
当前状态：步骤 1（队列消息解码）、步骤 2（第一层解析）、步骤 3（收件人归属与
未绑定黑名单/留档）已实现；绑定邮件入库与研判投递待实现，见本目录 README.md。
"""
