import { css, html } from "lit";
import { navigate } from "../../common/navigate";

const filters = [["all", "全部"], ["rooms", "房间"], ["environment", "环境与能源"], ["system", "系统"]];

export const homeHeader = (filter: string, change: (key: string) => void) => {
  const date = new Date();
  const subtitle = date.toLocaleDateString("zh-CN", { month:"long", day:"numeric", weekday:"long" });
  return html`
    <div class="qy-banner">
      <div class="qy-date">${subtitle}</div>
      <h1>欢迎回家</h1>
      <button class="qy-space" @click=${() => navigate("/lovelace/spaces")}>
        <ha-icon icon="mdi:cube-outline"></ha-icon>进入 3D 空间
        <ha-icon icon="mdi:arrow-top-right"></ha-icon>
      </button>
    </div>
    <div class="qy-tools">
      <h2>设备总览</h2>
      <div role="group" aria-label="分组筛选">
        ${filters.map(([id,label]) => html`<button aria-pressed=${filter===id} @click=${()=>change(id)}>${label}</button>`)}
      </div>
    </div>`;
};

export const homeStyles = css`
  :host([data-qy-home]) {
    --column-min-width: 364px;
    --column-max-width: 470px;
    --column-gap: 18px;
    --row-gap: 18px;
    --qy-ink: #1c3532;
    --qy-back: #edf3ef;
    --qy-panel: #f9fbfa;
    --qy-line: #dce7e1;
    background:var(--qy-back);
  }
  .wrapper.qy-home {position:relative; padding:24px clamp(20px,3.2vw,58px) 40px; isolation:isolate; color:var(--qy-ink);}
  .qy-home .section {
    min-width:0; align-self:stretch; background:var(--qy-panel); border:1px solid var(--qy-line);
    border-radius:20px; padding:16px 18px 18px; box-shadow:0 3px 8px #2b574205;
    --ha-heading-card-title-font-size:18px;
    --ha-heading-card-title-line-height:1.75;
    --ha-heading-card-title-font-weight:650;
    --ha-heading-card-title-color:var(--qy-ink);
    --ha-heading-card-title-min-width:72px;
    --ha-card-border-color:var(--qy-line);
    --ha-card-background:var(--card-background-color);
    --ha-card-box-shadow:none;
    --ha-card-border-radius:13px;
    --ha-section-grid-row-gap:10px;
  }
  .qy-home .section[hidden] {display:none}
  .qy-home .container {flex-grow:0; padding-top:0;}
  .qy-home .content {grid-template-columns:repeat(var(--content-column-count),minmax(0,1fr));}
  .qy-banner {position:relative; background:#e5eee7 url('/quanyu/valley.webp') center /100% 100% no-repeat; height:196px; flex:none; border-radius:23px; box-sizing:border-box; padding:28px 34px; color:#163c34;}
  .qy-date {font-size:14px; font-weight:500; color:#46655c; letter-spacing:1px;}
  .qy-banner h1,.qy-tools h2 {padding:0; margin:0; font-weight:700;}
  .qy-banner h1 {font-size:36px; line-height:1.25; letter-spacing:2px; margin-top:8px;}
  .qy-home hui-view-header {position:absolute; top:140px; left:calc(clamp(20px,3.2vw,58px) + 34px); padding:0; margin:0; width:max-content; max-width:calc(100% - 86px);}
  .qy-home button {cursor:pointer; display:inline-flex; align-items:center; justify-content:center; border:0; font:inherit; outline-offset:3px; transition:background-color .15s,color .15s;}
  .qy-home .qy-space {position:absolute; bottom:22px; right:24px; gap:9px; color:#fff; font-weight:600; background:#13483ef2; box-shadow:0 4px 16px #1133291f; border-radius:24px; height:44px; padding:0 17px; font-size:14px; --mdc-icon-size:19px;}
  .qy-space ha-icon:last-child {--mdc-icon-size:16px; margin-left:3px;}
  .qy-home .qy-space:hover {background:#0d6053;}
  .qy-tools {display:flex; flex-wrap:wrap; gap:12px; justify-content:space-between;align-items:center;margin:26px 0 17px;}
  .qy-tools h2 {font-size:23px;letter-spacing:.6px;}
  .qy-tools [role=group] {display:flex; gap:3px;}
  .qy-tools button {border-radius:24px; color:var(--secondary-text-color); background:transparent; font-size:14px; font-weight:500; padding:0 16px; height:35px;}
  .qy-tools button:hover {color:var(--qy-ink);background:var(--qy-line)}
  .qy-tools button[aria-pressed=true] {background:#176d5e; color:white;}
  @media (min-width:730px) and (max-width:870px) { :host([data-qy-home]) {--column-min-width:332px;} }
  @media(max-width:1000px){.qy-banner {background-size:auto 100%; background-position:65% 50%}}
  @media(max-width:870px){
    .wrapper.qy-home {padding:14px 12px 24px;--row-gap:14px}
    .qy-home .section {padding:12px; border-radius:17px}
    .qy-banner {height:203px; padding:21px 19px; background-size:100% 100%, 100% 100%, auto 176px; background-position:center,center,74% top; background-image:linear-gradient(0deg,#e5eee7 14%,transparent 34%),linear-gradient(90deg,#e8efe7ea,transparent 65%),url('/quanyu/valley.webp'); border-radius:18px;}
    .qy-date {font-size:12px;letter-spacing:0}
    .qy-banner h1 {font-size:27px;margin-top:3px;}
    .qy-home .qy-space {bottom:72px; left:18px; right:auto; height:36px; font-size:12px; gap:5px; padding:0 12px; --mdc-icon-size:15px;}
    .qy-home hui-view-header {top:163px;left:26px;max-width:calc(100% - 52px);}
    .qy-tools {margin:19px 2px 12px; gap:9px}
    .qy-tools h2 {font-size:19px;}
    .qy-tools button {font-size:13px; padding:0 10px;height:38px;}
    .qy-tools [role=group] {gap:0;}
  }
  @media(min-width:535px) and (max-width:870px){.qy-home .section{padding:12px 10px}.qy-home .qy-space{left:auto;right:18px;bottom:72px}.qy-home hui-view-header{left:31px;} .qy-banner {background-position:center,center,72% top}}
  @media (prefers-reduced-motion: reduce) { .qy-home button { transition:none; } }
  @media(max-width:360px){.qy-home .section{padding:9px}.qy-home hui-view-header{left:16px; max-width:calc(100% - 32px)}.qy-tools button{padding:0 8px}}
  @media(prefers-color-scheme:dark){:host([data-qy-home]){--qy-back:var(--primary-background-color);--qy-panel:var(--card-background-color);--qy-line:var(--divider-color);--qy-ink:var(--primary-text-color)}}
`;
