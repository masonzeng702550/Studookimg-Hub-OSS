# 推播 Cron 設定指南（cron-job.org 免費方案）

> 目的：讓 `/api/cron/notify` 每分鐘被觸發，以達成「開始 / 結束前 5 分鐘」的即時推播，並把未報到 / 未報離事件即時推播給 admin。

Vercel Hobby plan 限制 cron 每日一次，所以改用外部免費 cron 服務 [cron-job.org](https://cron-job.org) 每分鐘呼叫一次你部署網域的 `/api/cron/notify`。

---

## 一、後端準備

### 1.1 環境變數
在 Vercel 專案設定加入（若想防止濫用）：

| 變數 | 範例值 | 必要 |
|------|--------|------|
| `CRON_SECRET` | 自行產生的長隨機字串（≥ 32 字元） | 選配，**強烈建議** |
| `VAPID_CONTACT` | `mailto:admin@example.com` | 選配 |

若已設定 `CRON_SECRET`，呼叫 `/api/cron/notify` 時必須帶 `Authorization: Bearer <CRON_SECRET>` header，否則回 401。

### 1.2 VAPID 金鑰
確認 `VAPID_PUBLIC_KEY` 與 `VAPID_PRIVATE_KEY` 已設定（先前步驟）。若未產生：

```bash
python3 -c "from pywebpush import Vapid; v = Vapid(); v.generate_keys(); \
  print('PUBLIC=' + v.public_key.public_bytes().hex()); \
  print('PRIVATE=' + v.private_key.private_numbers().private_value.to_bytes(32,'big').hex())"
```
（或使用 `py-vapid` / `web-push-generate-vapid-keys`）

### 1.3 部署
推送後 Vercel 會自動重新部署。**首次部署時**會自動替 `CheckinNotification` 新增 `admin_pushed_at` 欄位（見 `app/__init__.py:_ensure_schema`）。

---

## 二、cron-job.org 設定

### 2.1 註冊
1. 前往 https://console.cron-job.org
2. 用 Google 帳號登入（免費）

### 2.2 建立 Cron Job
1. 點「Create cronjob」
2. 欄位填寫：

| 欄位 | 值 |
|------|------|
| **Title** | `Study Room push notify` |
| **URL** | `https://<你的-vercel-網域>/api/cron/notify` |
| **Schedule** | Every minute（每分鐘） |
| **Request method** | GET |

3. 「Advanced」→ **Headers**（如有設定 `CRON_SECRET`）：
   ```
   Authorization: Bearer <你的-CRON_SECRET>
   ```
4. 「Notifications」→ 開啟「Notify on failure」避免靜默失敗。
5. 儲存 → 立刻「Execute now」測試一次。

### 2.3 驗證
成功時 HTTP 200，回傳 JSON：
```json
{
  "status": "ok",
  "checked_at": "2026-04-18T12:34:00+08:00",
  "notifications_sent": 0,
  "admin_notifications_sent": 0,
  "errors": 0
}
```
若 `notifications_sent` 或 `admin_notifications_sent` > 0 代表真的送出去了。

---

## 三、推播內容說明

### 3.1 一般使用者
| 情境 | 時機 | 訊息 |
|------|------|------|
| 開始前 5 分鐘 | 每分鐘掃描匹配的 TimeSlot.start_time | `您在 <教室> 的借用將於 5 分鐘後開始` |
| 結束前 5 分鐘 | 每分鐘掃描匹配的 TimeSlot.end_time | `您在 <教室> 的借用將於 5 分鐘後結束` |

### 3.2 管理員（admin）
在一般推播之外，額外收到：

| 情境 | 觸發條件 | 訊息 |
|------|----------|------|
| 未報到 | 時段開始後 10 分鐘仍未報到 → 借用自動釋出 | `<使用者> 未於 <日期> <時段> 報到（<教室>），借用已自動釋出` |
| 未報離 | 時段結束後 5 分鐘仍未報離 | `<使用者> 未於 <日期> <時段> 報離（<教室>），請留意` |

每筆 `CheckinNotification` 只會推播一次（藉 `admin_pushed_at` 旗標防止重複）。

---

## 四、使用者端要求

讓 push 在**網站未開啟**時也能收到，使用者需：

1. 至少登入過自習室一次，並允許通知權限。
2. 桌面版：Chrome / Firefox / Edge / Safari 支援，關閉分頁 / 瀏覽器後仍可收。
3. **iOS**：必須將網站「加入主畫面」作為 PWA 後才支援 Web Push（iOS 16.4+）。請在 iPhone 上 Safari → 分享 → 加入主畫面 → 從主畫面圖示打開 → 登入一次。
4. 若使用者清空瀏覽器資料或刪除 PWA，訂閱失效，需重新登入網站一次。

---

## 五、監控與除錯

| 現象 | 可能原因 | 解法 |
|------|----------|------|
| `/api/cron/notify` 回 401 | `CRON_SECRET` header 沒帶或錯誤 | 檢查 cron-job.org Headers 設定 |
| `notifications_sent` 始終為 0 | 無人訂閱 / 無借用 / 時間未到 | 確認 `PushSubscription` 表有資料 |
| `admin_notifications_sent` = 0 | 沒有 admin 角色使用者訂閱，或無違規事件 | 以 admin 帳號登入並允許通知 |
| 推播送達延遲 > 2 分鐘 | cron-job.org 觸發有延遲 | 改用 Vercel Pro cron（`* * * * *`） |
| 410 Gone 錯誤 | 使用者的訂閱失效 | 程式會自動刪除該筆 `PushSubscription` |

可至 cron-job.org 的「Execution history」查看每次觸發的 HTTP 狀態與回應。

---

## 六、費用

| 服務 | 費用 |
|------|------|
| cron-job.org | 免費（每分鐘觸發、永久） |
| Vercel Hobby | 免費（serverless function 呼叫量有限但足夠每分鐘一次） |
| pywebpush | 免費（Python 套件） |
| Google / Apple / Mozilla push service | 免費（Web Push 規範） |

**總成本：0 元 / 月**。


