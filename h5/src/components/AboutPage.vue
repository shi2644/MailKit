<template>
  <div class="about-page">
    <div class="about-nav">
      <button class="about-back" @click="goBack">
        <span class="about-back__chevron"></span>
      </button>
      <span class="about-nav__title">关于 / About</span>
    </div>

    <div class="about-attribution">
      <div class="about-attribution__label">统一署名 / Official attribution</div>
      <div class="about-attribution__title">2026 AI Vibe Coding 大赛</div>
      <div class="about-attribution__org">
        主办单位｜香港中文大学（深圳）人文社科学院跨文化交流学科部
      </div>
      <div class="about-attribution__en">
        2026 AI Vibe Coding Competition<br />
        Presented by the Division of Intercultural Communication<br />
        School of Humanities and Social Science<br />
        The Chinese University of Hong Kong, Shenzhen
      </div>
    </div>

    <section class="about-card">
      <h1>MailKitt：AI 邮件守门人</h1>
      <p class="about-tag">读完每一封邮件，只把真正需要你处理的事推到面前。</p>
      <p>
        面向校园师生，用 AI 从海量邮件中按每个人的关注点做个性化筛选与推荐，
        并把重要事项自动整理成日程与提醒，日程可以直接联动苹果日历。小程序、
        H5 与微信服务号共用同一套邮件 Agent：既能逐封研判、检索和转日程，
        也能用一句话完成邮件与日程操作。
      </p>
      <p class="about-small">
        作者：石昊昱 · 香港中文大学（深圳）理工学院 / 永平书院 ·
        2026 AI Vibe Coding 大赛
      </p>
    </section>

    <section class="about-card about-calendar">
      <h2>重点：日程会自动联动苹果日历</h2>
      <p>
        MailKitt 里创建的日程，不只是在应用内提醒。配置一次 CalDAV 后，日程会直接
        出现在 iPhone、iPad 或 Mac 的系统日历里，时间、地点和提醒一起同步；后续修改
        会更新，完成后会从系统日历收起，避免过期事项堆积。
      </p>
      <ul>
        <li>一次配置，之后自动同步，不用逐条导出或手动复制；</li>
        <li>邮件转成的截止时间、考试和活动，都能进入苹果日历；</li>
        <li>苹果日历里看到的，就是 MailKitt 里正在执行的日程。</li>
      </ul>
      <p class="about-small">
        配置入口：小程序 → 日程 → 系统日历自动同步（CalDAV）。iPhone：设置 →
        日历 → 账户 → 添加账户 → 其他 → 添加 CalDAV 账户，填入服务器、账号和密码。
      </p>
    </section>

    <section class="about-card">
      <h2>你可以在这里看到</h2>
      <ul>
        <li>真实收件箱、AI 邮件研判、邮件详情与原文；</li>
        <li>邮件转日程、提醒、订阅、早报/晚报；</li>
        <li>苹果日历联动：配置一次 CalDAV，日程自动进入系统日历；</li>
        <li>邮件 Agent：自然语言查邮件、管日程、补画像、做推荐；</li>
        <li>我的画像、归档简报、通知；</li>
        <li>服务号绑定、文字/语音对话与主动提醒的产品说明。</li>
      </ul>
    </section>

    <section class="about-card">
      <h2>链接</h2>
      <div class="about-links">
        <a href="http://127.0.0.1:8080/">本地演示首页</a>
      </div>
    </section>

    <section class="about-card about-privacy">
      <h2>数据与隐私</h2>
      <p>
        评委直进链接展示作者本人的真实邮箱与日程，仅用于本次校内评审，请勿转发到校外。
        项目不使用虚构数据冒充真实展示；前端不暴露密钥；服务号绑定使用一次性 6 位码。
      </p>
    </section>

    <p class="about-footer">MailKitt / 邮箱助手 · 2026</p>
  </div>
</template>

<script setup lang="ts">
import { useRouter } from "vue-router";

const router = useRouter();

function goBack() {
  if (window.history.length > 1) {
    router.back();
    return;
  }
  void router.replace("/");
}
</script>

<style scoped>
.about-page {
  min-height: 100vh;
  padding: 18px 20px calc(40px + env(safe-area-inset-bottom));
  background: var(--cove-bg, #f3f4f5);
  color: #17181a;
}
.about-nav {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 44px;
  margin-bottom: 14px;
}
.about-back {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.9);
  box-shadow: 0 6px 18px -10px rgba(23, 40, 33, 0.35);
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.about-back__chevron {
  width: 9px;
  height: 9px;
  border-left: 2px solid #17181a;
  border-bottom: 2px solid #17181a;
  transform: rotate(45deg) translate(1px, -1px);
}
.about-nav__title {
  font-size: 15px;
  font-weight: 600;
  color: #6b7078;
}
.about-attribution {
  background: linear-gradient(135deg, #1d6b56 0%, #14523f 100%);
  color: #fff;
  border-radius: 16px;
  padding: 16px 18px;
  box-shadow: 0 16px 36px -20px rgba(15, 74, 60, 0.55);
}
.about-attribution__label {
  font-size: 10px;
  letter-spacing: 1px;
  opacity: 0.72;
  text-transform: uppercase;
}
.about-attribution__title {
  margin-top: 6px;
  font-size: 18px;
  font-weight: 700;
  line-height: 1.4;
}
.about-attribution__org {
  margin-top: 4px;
  font-size: 12.5px;
  line-height: 1.6;
  opacity: 0.9;
}
.about-attribution__en {
  margin-top: 8px;
  font-size: 10.5px;
  line-height: 1.55;
  opacity: 0.72;
}
.about-card {
  margin-top: 14px;
  padding: 16px 18px;
  border-radius: 14px;
  background: #fff;
  box-shadow: 0 10px 30px -22px rgba(23, 40, 33, 0.35);
}
.about-card h1 {
  margin: 0 0 4px;
  font-size: 20px;
  line-height: 1.35;
}
.about-card h2 {
  margin: 0 0 8px;
  font-size: 15px;
  color: #17594a;
}
.about-calendar {
  border: 1px solid rgba(23, 89, 74, 0.22);
  background: linear-gradient(135deg, #f3f7f5 0%, #ffffff 62%);
}
.about-calendar h2 {
  color: #14523f;
}
.about-calendar li::marker {
  color: #17594a;
}
.about-tag {
  margin: 0 0 8px;
  color: #6b7078;
  font-size: 12.5px;
}
.about-card p,
.about-card li {
  font-size: 12.5px;
  line-height: 1.75;
  color: #3b4147;
}
.about-card ul {
  margin: 6px 0 0;
  padding-left: 18px;
}
.about-small {
  color: #8a8f98 !important;
  font-size: 11px !important;
}
.about-links {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.about-links a {
  display: block;
  padding: 10px 12px;
  border-radius: 10px;
  background: #f3f7f5;
  color: #17594a;
  text-decoration: none;
  font-size: 12.5px;
  font-weight: 600;
}
.about-privacy p {
  color: #6b7078;
}
.about-footer {
  margin-top: 18px;
  color: #a7abb2;
  font-size: 10.5px;
  text-align: center;
}
</style>
