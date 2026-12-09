/** 语音转文字：录音上传到服务端，统一走腾讯云 ASR。 */

import { BASE_URL } from "../config";
import { getAccessToken } from "../utils/storage";

export interface VoiceTextResult {
  text: string;
}

/** 上传本地录音文件，返回识别文字。 */
export function transcribeVoice(filePath: string): Promise<string> {
  const token = getAccessToken();
  return new Promise<string>((resolve, reject) => {
    wx.uploadFile({
      url: `${BASE_URL}/voice/transcribe`,
      filePath,
      name: "file",
      formData: { voice_format: "mp3" },
      header: token ? { Authorization: `Bearer ${token}` } : {},
      success: (response) => {
        if (response.statusCode >= 200 && response.statusCode < 300) {
          try {
            const body = JSON.parse(response.data) as VoiceTextResult;
            if (body.text) {
              resolve(body.text);
              return;
            }
          } catch {
            // fall through
          }
          reject(new Error("语音识别结果为空"));
          return;
        }
        reject(new Error(`语音识别失败（${response.statusCode}）`));
      },
      fail: () => reject(new Error("语音上传失败，请检查网络")),
    });
  });
}
