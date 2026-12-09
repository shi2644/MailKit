<template>
  <view class="h5-qr-page">
    <view class="h5-native-nav h5-qr-nav">
      <button class="h5-native-nav__back" @click="goBack">
        <view class="h5-native-nav__chevron"></view>
      </button>
      <view class="h5-native-nav__title">扫码打开 MailKit</view>
    </view>

    <view class="h5-qr-card">
      <canvas ref="canvasRef"></canvas>
      <view class="h5-qr-url">{{ targetUrl }}</view>
    </view>

    <view class="h5-qr-actions">
      <button class="primary" @click="copyLink">复制链接</button>
      <button class="secondary" @click="downloadQr">保存二维码</button>
    </view>

    <view class="h5-qr-tip">
      用手机相机或微信扫一扫打开；也可以把二维码投到屏幕上让同学扫码。
    </view>
  </view>
</template>

<script setup lang="ts">
import QRCode from "qrcode";
import { computed, nextTick, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { showToast } from "@/runtime/ui";

const route = useRoute();
const router = useRouter();
const canvasRef = ref<HTMLCanvasElement | null>(null);

const targetUrl = computed(() => {
  const raw = route.query.url;
  const value = Array.isArray(raw) ? raw[0] : raw;
  if (value) return decodeURIComponent(String(value));
  return `${window.location.origin}/`;
});

function goBack() {
  if (window.history.length > 1) router.back();
  else void router.replace("/");
}

async function render() {
  await nextTick();
  const canvas = canvasRef.value;
  if (!canvas) return;
  await QRCode.toCanvas(canvas, targetUrl.value, {
    width: 560,
    margin: 1,
    color: { dark: "#17181a", light: "#ffffff" },
    errorCorrectionLevel: "M",
  });
  canvas.style.width = "100%";
  canvas.style.height = "auto";
}

async function copyLink() {
  try {
    await navigator.clipboard.writeText(targetUrl.value);
    showToast({ title: "链接已复制" });
  } catch {
    const area = document.createElement("textarea");
    area.value = targetUrl.value;
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    document.body.removeChild(area);
    showToast({ title: "链接已复制" });
  }
}

async function downloadQr() {
  const canvas = canvasRef.value;
  if (!canvas) return;
  const link = document.createElement("a");
  link.download = "mailkit-qr.png";
  link.href = canvas.toDataURL("image/png");
  link.click();
}

onMounted(render);
</script>

<style scoped>
.h5-qr-nav {
  margin: -24px -20px 0;
  height: 52px;
  padding-top: env(safe-area-inset-top);
}
.h5-qr-tip {
  margin: 18px 12px 0;
  color: #8a8f98;
  font-size: 12px;
  line-height: 1.6;
  text-align: center;
}
</style>
