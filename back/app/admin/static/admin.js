/* MailKit Admin 交互：附件图片预览与复制正文。 */
(() => {
  "use strict";

  const lightbox = document.getElementById("lightbox");
  const lightboxImage = document.getElementById("lightbox-image");

  /**
   * 打开附件图片预览。
   * @param {HTMLElement} trigger 带 data-lightbox 的元素
   */
  const openLightbox = (trigger) => {
    if (!lightbox || !lightboxImage) return;
    lightboxImage.src = trigger.dataset.lightbox || "";
    lightboxImage.alt = trigger.dataset.lightboxTitle || "附件预览";
    lightbox.showModal();
  };

  /**
   * 复制文本；非安全上下文退回 execCommand。
   * @param {string} text 要复制的文本
   */
  const copyText = async (text) => {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    document.execCommand("copy");
    document.body.removeChild(area);
  };

  /**
   * 复制目标元素的纯文本内容，并短暂提示。
   * @param {HTMLElement} button 带 data-copy-target 的按钮
   */
  const copyTarget = async (button) => {
    const target = document.getElementById(button.dataset.copyTarget || "");
    if (!target) return;

    try {
      await copyText(target.innerText);
      const original = button.textContent;
      button.textContent = "已复制";
      window.setTimeout(() => {
        button.textContent = original;
      }, 1600);
    } catch (error) {
      console.warn("复制失败", error);
    }
  };

  /**
   * 打开回复对应的推理弹窗。
   * @param {HTMLElement} trigger 带 data-trace-open 的按钮
   */
  const openTraceModal = (trigger) => {
    const dialog = document.getElementById(trigger.dataset.traceOpen || "");
    if (!dialog) return;

    // 同一时间只保留一个推理弹窗。
    document.querySelectorAll("dialog.trace-modal[open]").forEach((opened) => {
      if (opened !== dialog) opened.close();
    });
    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  };

  document.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-lightbox]");
    if (trigger) {
      openLightbox(trigger);
      return;
    }

    if (event.target.closest("[data-lightbox-close]")) {
      lightbox?.close();
      return;
    }

    const traceTrigger = event.target.closest("[data-trace-open]");
    if (traceTrigger) {
      openTraceModal(traceTrigger);
      return;
    }

    const traceClose = event.target.closest("[data-trace-close]");
    if (traceClose) {
      traceClose.closest("dialog.trace-modal")?.close();
      return;
    }

    const copyButton = event.target.closest("[data-copy-target]");
    if (copyButton) copyTarget(copyButton);
  });

  lightbox?.addEventListener("click", (event) => {
    if (event.target === lightbox) lightbox.close();
  });

  // 点击遮罩关闭推理弹窗；Esc 由原生 dialog 处理。
  document.querySelectorAll("dialog.trace-modal").forEach((dialog) => {
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) dialog.close();
    });
  });

  // 通过 ?trace= 直接打开指定的一轮推理。
  document.querySelectorAll("dialog.trace-modal[data-auto-open='true']").forEach((dialog) => {
    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  });
})();
