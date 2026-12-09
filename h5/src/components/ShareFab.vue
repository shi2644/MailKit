<template>
  <button class="h5-share-fab" @click="open">
    <span class="h5-share-fab__icon"></span>
    <span>二维码</span>
  </button>
</template>

<script setup lang="ts">
import { navigateTo } from "@/runtime/nav";

function open() {
  const url = `${window.location.origin}/`;
  navigateTo(`/qr?url=${encodeURIComponent(url)}`);
}
</script>
