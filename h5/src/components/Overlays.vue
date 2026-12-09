<template>
  <view v-if="ui.toast.visible" class="wx-toast">{{ ui.toast.title }}</view>

  <view v-if="ui.loading.visible" class="wx-loading">
    <view class="wx-loading__box">
      <view class="wx-loading__spinner"></view>
      <view v-if="ui.loading.title">{{ ui.loading.title }}</view>
    </view>
  </view>

  <view v-if="ui.modal.visible" class="wx-mask" @click.self="onMaskCancel">
    <view class="wx-modal">
      <view class="wx-modal__body">
        <view v-if="ui.modal.title" class="wx-modal__title">{{ ui.modal.title }}</view>
        <view v-if="ui.modal.content && !ui.modal.editable" class="wx-modal__content">{{ ui.modal.content }}</view>
        <input
          v-if="ui.modal.editable"
          ref="modalInput"
          v-model="ui.modal.value"
          class="wx-modal__input"
          :placeholder="ui.modal.placeholderText"
          @keyup.enter="resolveModal(true)"
        />
      </view>
      <view class="wx-modal__actions">
        <button
          v-if="ui.modal.showCancel"
          class="wx-modal__action"
          @click="resolveModal(false)"
        >
          {{ ui.modal.cancelText }}
        </button>
        <button
          class="wx-modal__action wx-modal__action--primary"
          :style="{ color: ui.modal.confirmColor }"
          @click="resolveModal(true)"
        >
          {{ ui.modal.confirmText }}
        </button>
      </view>
    </view>
  </view>

  <view v-if="ui.sheet.visible" class="wx-mask" @click.self="cancelSheet">
    <view class="wx-sheet">
      <view v-if="ui.sheet.alertText" class="wx-sheet__alert">
        {{ ui.sheet.alertText }}
      </view>
      <button
        v-for="(item, index) in ui.sheet.itemList"
        :key="index"
        class="wx-sheet__item"
        @click="resolveSheet(index)"
      >
        {{ item }}
      </button>
      <button class="wx-sheet__cancel" @click="cancelSheet">取消</button>
    </view>
  </view>

  <view v-if="ui.preview.visible" class="wx-preview" @click.self="closePreview">
    <img :src="ui.preview.url" alt="" />
    <button class="wx-preview__save" @click.stop="savePreview">保存图片</button>
    <button class="wx-preview__close" @click.stop="closePreview" aria-label="关闭">×</button>
  </view>
</template>

<script setup lang="ts">
import { nextTick, ref, watch } from "vue";
import { ui, cancelSheet, closePreview, resolveModal, resolveSheet } from "@/runtime/ui";

const modalInput = ref<HTMLInputElement | null>(null);

watch(
  () => ui.modal.visible,
  async (visible) => {
    if (!visible || !ui.modal.editable) return;
    await nextTick();
    modalInput.value?.focus();
  }
);

function onMaskCancel() {
  if (ui.modal.showCancel) resolveModal(false);
}

function savePreview() {
  const url = ui.preview.url;
  if (!url) return;
  const link = document.createElement("a");
  link.href = url;
  link.download = "mailkit-image";
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}
</script>
