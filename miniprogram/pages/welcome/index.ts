/**
 * 欢迎页（S01）。
 *
 * 冷启动入口：品牌介绍 + 三条价值点；已登录直接按引导状态分流。
 */

import * as authService from "../../services/auth";
import { goAfterLogin } from "../../utils/navigate";
import { getStatusBarHeight } from "../../utils/system";

Page({
  data: {
    statusBarHeight: 44,
  },

  onLoad() {
    this.setData({ statusBarHeight: getStatusBarHeight() });
    if (authService.isLoggedIn()) {
      goAfterLogin();
    }
  },

  onStart() {
    wx.navigateTo({ url: "/pages/register/index" });
  },

  onLogin() {
    wx.navigateTo({ url: "/pages/login/index" });
  },
});
