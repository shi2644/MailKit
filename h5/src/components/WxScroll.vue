<template>
  <div ref="root" class="wx-scroll" :class="{ 'wx-scroll-x': scrollX }">
    <slot />
  </div>
</template>

<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from "vue";

const props = defineProps<{
  scrollY?: boolean;
  scrollX?: boolean;
  scrollIntoView?: string;
}>();

const root = ref<HTMLElement | null>(null);

function scrollToTarget() {
  if (!props.scrollIntoView) return;
  const id = String(props.scrollIntoView).replace(/^#/, "");
  void nextTick(() => {
    const target =
      root.value?.querySelector(`#${CSS.escape(id)}`) ||
      document.getElementById(id);
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  });
}

watch(() => props.scrollIntoView, scrollToTarget);
onMounted(scrollToTarget);
</script>
