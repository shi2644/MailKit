<template>
  <span
    ref="root"
    class="wx-switch"
    :class="{ 'is-checked': checked }"
    :style="{ '--wx-switch-color': color || '#17594a' }"
    @click.stop="toggle"
  ></span>
</template>

<script setup lang="ts">
const props = defineProps<{
  checked?: boolean;
  color?: string;
  disabled?: boolean;
}>();

import { ref } from "vue";

const emit = defineEmits<{
  (event: "change", payload: any): void;
}>();

const root = ref<HTMLElement | null>(null);

function toggle() {
  if (props.disabled) return;
  const next = !props.checked;
  emit("change", {
    detail: { value: next },
    currentTarget: root.value,
    target: root.value,
  });
}
</script>
