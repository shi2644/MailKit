<template>
  <div class="wx-web-view">
    <iframe
      v-if="src"
      :src="src"
      referrerpolicy="no-referrer"
      allow="fullscreen"
      @error="onError"
    ></iframe>
  </div>
</template>

<script setup lang="ts">
const props = defineProps<{ src?: string }>();
const emit = defineEmits<{ (event: "error", payload: { detail: Record<string, unknown> }): void }>();

function onError() {
  emit("error", { detail: {} });
}
</script>
