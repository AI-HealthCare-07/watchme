// 저녁 폰 알림 켜기·끄기. JS가 없거나 서버 키가 없으면 상자가 보이지 않고 나머지 화면은 그대로다.
(() => {
  const box = document.querySelector(".push");
  if (!box) return;
  const { key, token, time } = box.dataset;
  const scope = `/c/${token}`;

  // 어제 열어 둔 화면을 알림이 다시 띄우면 어제 칸에 기록하게 된다. 날짜(KST)가 바뀌었으면 오늘 화면을 새로 연다
  const refreshIfOld = () => {
    const today = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
    if (document.hidden || box.dataset.date === today || sessionStorage.refreshed === today) return;
    sessionStorage.refreshed = today; // 폰 시계가 어긋나 있어도 하루 한 번만(새로고침 반복 방지)
    location.replace(scope);
  };
  refreshIfOld();
  document.addEventListener("visibilitychange", refreshIfOld);
  window.addEventListener("focus", refreshIfOld);
  window.addEventListener("pageshow", (e) => { if (e.persisted) refreshIfOld(); });

  // 홈 화면 앱에는 뒤로 버튼이 없다: PDF는 새 창으로, 로고는 랜딩 대신 기록 화면으로
  if (navigator.standalone || matchMedia("(display-mode: standalone)").matches) {
    document.querySelectorAll('a[href$=".pdf"]').forEach((a) => { a.target = "_blank"; });
    document.querySelector(".brand").href = scope;
  }

  const show = (text, ...buttons) => {
    const focused = box.contains(document.activeElement); // 누른 버튼이 사라져도 키보드·화면낭독기가 자리를 잃지 않게
    box.replaceChildren(...(text ? [Object.assign(document.createElement("p"), { textContent: text })] : []), ...buttons);
    box.hidden = false;
    if (focused) (buttons[0] ?? box).focus();
  };
  const button = (label, cls, onclick) =>
    Object.assign(document.createElement("button"), { type: "button", className: cls, textContent: label, onclick });
  const post = async (path, endpoint) => {
    const r = await fetch(`${scope}/${path}`, { method: "POST", body: new URLSearchParams({ endpoint }) });
    if (!r.ok) throw new Error(r.status);
  };

  const copyUrl = async () => {
    const url = location.origin + scope;
    try {
      await navigator.clipboard.writeText(url);
      show("주소를 복사했어요. 크롬(아이폰은 사파리)에 붙여 넣어 열어 주세요.");
    } catch {
      prompt("이 주소를 복사해 주세요", url); // 카톡 안 브라우저는 클립보드를 막기도 한다
    }
  };
  const inKakao = /KAKAOTALK/i.test(navigator.userAgent);
  // 카톡 밖으로 넘긴다. 안드로이드는 크롬을 콕 집는다: 기본 브라우저가 삼성 인터넷이면 다크 모드에서 화면을 어둡게 바꾼다.
  // 아이폰은 기본 브라우저로(공식 문서에 없는 주소). 안 열릴 때를 위해 복사도 남긴다
  const openOutside = () => {
    const android = /Android/i.test(navigator.userAgent);
    return Object.assign(document.createElement("a"), {
      className: "btn btn-sm", textContent: android ? "크롬으로 열기" : "브라우저로 열기",
      href: android
        ? `intent://${location.host}${scope}#Intent;scheme=${location.protocol.slice(0, -1)};package=com.android.chrome;end`
        : `kakaotalk://web/openExternal?url=${encodeURIComponent(location.origin + scope)}`,
    });
  };
  const otherBrowser = () =>
    show("크롬(아이폰은 사파리)에서 열면 저녁 알림을 받을 수 있어요.", ...(inKakao ? [openOutside()] : []), button("주소 복사", "linkish", copyUrl));
  const denied = () => show("알림이 꺼져 있어요. 폰 설정에서 Watchme 알림을 켜 주세요.");
  const ask = (text, onclick) => show(text, button(`${time}에 알려 주세요 🔔`, "btn btn-sm", onclick));
  const addToHome = () =>
    show("아이폰은 홈 화면에 추가해야 알림이 와요. ① 공유 버튼 ② '홈 화면에 추가' ③ 새로 생긴 아이콘으로 열고 이 버튼을 다시 눌러 주세요.");
  const on = (sub) => show(`🔔 ${time} 알림 켜짐`, button("끄기", "linkish", () => turnOff(sub)));

  async function turnOn(e) {
    if (e.target.ariaDisabled === "true") return; // disabled로 막으면 초점이 사라진다
    e.target.ariaDisabled = "true";
    let sub;
    try {
      // 아이폰은 누른 직후에만 권한을 물을 수 있어서 가장 먼저 부른다
      if (await Notification.requestPermission() !== "granted") return Notification.permission === "denied" ? denied() : ask("", turnOn);
      await navigator.serviceWorker.register("/sw.js", { scope });
      const reg = await navigator.serviceWorker.ready;
      const raw = atob(key.replace(/-/g, "+").replace(/_/g, "/"));
      sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: Uint8Array.from(raw, (c) => c.charCodeAt(0)) });
      await post("push", sub.endpoint);
      on(sub);
      turnOffOthers(reg).catch(() => {});
    } catch (err) {
      await sub?.unsubscribe().catch(() => {}); // 서버가 모르는 구독이 '켜짐'으로 보이지 않게
      ask(err.message === "409" ? "알림은 기기 5대까지 켤 수 있어요. 다른 기기에서 끈 뒤 다시 눌러 주세요."
        : "알림을 켜지 못했어요. 잠시 후 다시 눌러 주세요.", turnOn);
    }
  }

  // 이 폰에 남은 예전 체험의 알림은 끈다: 새 체험에 기록한 날에도 예전 체험 때문에 울리지 않게
  async function turnOffOthers(mine) {
    for (const reg of await navigator.serviceWorker.getRegistrations()) {
      const old = reg.scope !== mine.scope && await reg.pushManager.getSubscription();
      if (!old) continue;
      await fetch(`${new URL(reg.scope).pathname}/push/off`, { method: "POST", body: new URLSearchParams({ endpoint: old.endpoint }) });
      await old.unsubscribe();
    }
  }

  async function turnOff(sub) {
    try {
      await post("push/off", sub.endpoint);
      await sub.unsubscribe();
      ask("", turnOn);
    } catch {
      show("끄지 못했어요. 잠시 후 다시 눌러 주세요.", button("끄기", "linkish", () => turnOff(sub)));
    }
  }

  (async () => {
    const supported = "PushManager" in window && "serviceWorker" in navigator && "Notification" in window;
    if (inKakao && !supported) return otherBrowser();
    if (navigator.standalone === false) return ask("", addToHome); // 아이폰·아이패드 브라우저 (홈 화면 앱이면 true)
    if (!supported) return otherBrowser();
    if (Notification.permission === "denied") return denied();
    const reg = await navigator.serviceWorker.getRegistration(scope);
    const sub = await reg?.pushManager.getSubscription();
    if (!sub) return ask("", turnOn);
    on(sub);
    post("push", sub.endpoint).catch(() => {}); // 서버 쪽 주소가 지워졌으면 다시 등록된다
  })().catch(() => ask("", turnOn)); // 상태를 못 읽어도 버튼은 보여 준다(다시 켜도 같은 구독)
})();
