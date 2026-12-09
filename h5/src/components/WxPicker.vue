<template>
  <span ref="root" class="wx-picker" @click.stop>
    <slot />
    <input
      v-if="mode === 'date' || mode === 'time'"
      class="wx-picker__proxy"
      :type="mode"
      :value="nativeValue"
      :min="start || undefined"
      :max="end || undefined"
      @click.stop
      @change="onNativeChange"
    />
    <select
      v-else
      class="wx-picker__proxy"
      :value="String(value ?? 0)"
      @click.stop
      @change="onSelectChange"
    >
      <option
        v-for="(item, index) in range || []"
        :key="index"
        :value="index"
      >
        {{ item }}
      </option>
    </select>
  </span>
</template>

<script setup lang="ts">
import { computed, ref } from "vue";

const props = defineProps<{
  mode?: string;
  value?: string | number;
  range?: Array<string | number>;
  start?: string;
  end?: string;
  disabled?: boolean;
}>();

const emit = defineEmits<{
  (event: "change", payload: any): void;
}>();

const root = ref<HTMLElement | null>(null);

const nativeValue = computed(() => {
  const raw = String(props.value ?? "");
  if (props.mode === "date") return raw.slice(0, 10);
  if (props.mode === "time") return raw.slice(0, 5);
  return raw;
});

function onNativeChange(event: Event) {
  const target = event.target as HTMLInputElement;
  emit("change", {
    detail: { value: target.value },
    currentTarget: root.value,
    target: root.value,
  });
}

function onSelectChange(event: Event) {
  const target = event.target as HTMLSelectElement;
  emit("change", {
    detail: { value: Number(target.value) },
    currentTarget: root.value,
    target: root.value,
  });
}
</script>
