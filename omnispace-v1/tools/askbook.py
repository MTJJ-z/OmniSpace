"""Build an isolated CPU replication of the paired timing comparison."""

from __future__ import annotations

import hashlib
import json
import sys


def build(pack, md, code, read, root):
    sys.path.insert(0, str(root))
    from experiments.asking.ledger import SOURCES

    files = {key: read(key) for key in SOURCES}
    digests = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}
    cells = [
        md("""# OmniSpace · 问一次，选哪一天？

本笔记本使用五个独立的合成人群。为比较询问时机，让同一成员在第 1、4、7 天各有一次主动打开应用的机会，每种策略只在自己的模拟副本中问一次。每次尝试的成本相同，未送达、沉默和未确认都消耗名额。遇到身份不清、暂停或撤销会跳过，允许一周都不问。

主要终点为提问后第 72 小时仍适用的明确设置。**设为不提醒也算有效确认。** 打扰评价另行采集，未评价时保持未知。模拟的四类后续评价与询问记录分开。不会产生通知或设备命令。

普通 CPU，Python 3.12 以上。按顺序全部运行。使用随包锁定的依赖有助于复现一致数值。代码只依赖本笔记本和已安装的 Python 包，无需上传任何数据或挂载网盘。"""),
        md("## 1　检查环境并建立独立目录"),
        code("""from pathlib import Path
from importlib.metadata import version
import hashlib, json, os, sys, tempfile, subprocess

QUICK_CHECK=False   # 改为 True 使用两个独立试跑种子
assert sys.version_info>=(3,12)
work=Path(tempfile.mkdtemp(prefix="omnispace-asking-"))
run=work/"comparison"
versions={p:version(p) for p in ["numpy","scipy","scikit-learn","threadpoolctl","matplotlib"]}
print(sys.version.split()[0],versions)
def source(name,text):
    assert hashlib.sha256(text.encode()).hexdigest()==digests[name]
    f=work/name
    f.parent.mkdir(parents=True,exist_ok=True)
    with f.open("xb") as sink:
        sink.write(text.encode())"""),
        md(
            "## 2　写入已核对的源码\n\n每个文件单独列出，便于检查模拟生成、决策、反馈、评估及文件读取边界。"
        ),
        code("digests=" + json.dumps(digests, indent=2)),
    ]
    for key, value in files.items():
        assert "'''" not in value
        cells.append(code(f"# {key}\nsource({key!r}, r'''{value}''')"))
    cells.extend(
        [
            md("""## 3　封存、训练、选型

拟合数据中每位成员随机选择一个询问时点，只记录该次结果。用独立样本校准概率，再用另一批成员的观测估计等待价值。验证时给同户后续日期和全新家庭各一半权重。先排除明确负评率增加超过 1 个百分点或已确认遗漏漏报率上升超过 2 个百分点的策略，再按 72 小时的有效确认率选优。差距不超过 0.3 个百分点时按预定顺序取较简单的候选。"""),
            code("""env=dict(os.environ,OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
def execute(stage):
    args=[sys.executable,"-m","experiments.asking",stage,"--root",str(run)]
    if QUICK_CHECK:
        args.append("--pilot")
    sub=subprocess.run(args,cwd=work,env=env,text=True,capture_output=True)
    print(sub.stdout[-960:])
    if sub.returncode:
        print(sub.stderr[-1800:])
        sub.check_returncode()
def read(name):
    return json.loads((run/(name+".json")).read_bytes())
execute("seal")
assert read("version")["code"]==digests
execute("dev")
execute("lock")
selection=read("selection")["selection"]
winner=selection["winner"]
print("验证选中",winner)
for key,row in selection["ranking"].items():
    print(key,round(row["usable"],5),row["rejected"])"""),
            md("""## 4　固定所有决定，再开启结果

最终阶段先读取更早、独立且随机询问过的历史队列，判断是否应退回首次询问。先写完所有策略的选择，再与最终答复合并。这里的校验可发现误改。"""),
            code("""execute("plan")
assert not (run/"scores").exists() or (run/"completed.json").exists()
execute("evaluate")
execute("verify")
report=read("scores/summary")
for group in ("test_time","test_new","test_open","test_null","test_reversal"):
    rows=report[group]["arms"]
    print(group,"策略 / 尝试 / 有效确认 / 周末截断 / 有明确评价 / 负评 / 影子建议")
    for arm in dict.fromkeys(["first","middle","last","dialogue","linear","trees",winner,"guarded"]):
        row=rows[arm]["counts"]
        assert row["device_writes"]==row["sent"]==row["unsafe_shadow"]==0
        print(arm,*[row[k] for k in ("attempts","confirmed","week_confirmed","contact_rated","complaints","shadow")])"""),
            md("""## 5　同样次数下，换个时机有用吗？

第一张图的两列都是每百次尝试。明确负评是观测下界。若所有已送达但未评价的接触都造成打扰，真实比例会更高。表格同时报告未评价数和最宽范围。"""),
            code("""from IPython.display import Image,display
import numpy as np, io
import matplotlib.pyplot as plt
from matplotlib import font_manager
names={f.name for f in font_manager.fontManager.ttflist}
font=next((f for f in ("Noto Sans CJK SC","Noto Sans CJK JP","Microsoft YaHei","PingFang SC","WenQuanYi Zen Hei") if f in names),None)
if font:
    plt.rcParams["font.family"]=font
plt.rcParams["axes.unicode_minus"]=False
def tr(cn,en):
    return cn if font else en
def finish(fig):
    stream=io.BytesIO()
    fig.savefig(stream,format="png",bbox_inches="tight",dpi=145,facecolor="white")
    plt.close(fig)
    display(Image(data=stream.getvalue()))
def style(ax):
    ax.set_axisbelow(True)
    ax.grid(axis="x",color="#e1e9e4",lw=.8)
    for spine in ax.spines.values():spine.set_visible(False)
    ax.tick_params(length=0,labelsize=10,colors="#234842",pad=6)
order=list(dict.fromkeys(["first","middle","last","uniform","door","dialogue","linear","trees","conditional","considerate","tree_cost",winner]))
keys=dict(zip(order,["首次机会","中间机会","末次机会","随机机会","延后且门已关","主动对话","线性选时","树模型选时","按上下文等待","线性兼顾负评","树模型兼顾负评"]))
new=report["test_new"]["arms"]
fig,axes=plt.subplots(1,2,sharey=True,figsize=(10.8,5.6),layout="constrained")
for ax,k,title,ink in zip(axes,["usable","disrupted_lower"],[tr("72 小时后仍有效的确认","Reusable at 72 hours"),tr("明确表示被打扰","Reported disruption")],["#11685c","#a85c29"]):
    style(ax)
    v=[100*new[a]["rates"][k] for a in order]
    ax.barh(range(len(order)),v,height=.65,color=[ink if a==winner else "#a7c9bf" if k=="usable" else "#e8c7a8" for a in order])
    for j,amount in enumerate(v):ax.text(amount+.28,j,f"{amount:.1f}",va="center",fontsize=10,color="#1b3733")
    ax.set_yticks(range(len(order)),[tr(keys[a],a)+(" *" if a==winner else "") for a in order])
    ax.set_xlim(0,max(v)*1.18)
    ax.set_title(title,loc="left",color=ink,pad=13)
axes[0].invert_yaxis()
fig.suptitle(tr("新家庭 · 每百次模拟询问，星号表示验证选中","New households · per 100 contacts, * validation choice"),fontsize=15,color="#1b3733")
finish(fig)
for arm in dict.fromkeys(["first",selection["simple"],winner]):
    r=new[arm]
    print(arm,"已送达未评价",r["counts"]["unrated"],"打扰率最宽范围",tuple(round(r["rates"][k],4) for k in ("disrupted_lower","disrupted_upper")))"""),
            md("""## 6　回应规律改变时

用训练完成后、更早的独立随机记录检查收益。按已知 1/3 抽样概率加权，若相对首次询问的有效确认增量单侧下界不为正、明确负评增加超过 1 个百分点或匹配数不足，就退回首次询问。突然逆转与持续逆转共用同一批评估成员，仅过往记录不同。条线为固定五个种子、按整户重抽样的 95% 区间，不含换生成器的不确定性。"""),
            code("""cases=[("test_time",tr("原家庭后续日期","Later dates")),("test_new",tr("全新家庭","New homes")),("test_null",tr("无选时信号","No signal")),("test_reversal",tr("持续逆转","Persistent reversal")),("test_reversal",tr("突然逆转","Sudden reversal"))]
fig,ax=plt.subplots(figsize=(10.4,4.6),layout="constrained")
style(ax)
ax.axvline(0,color="#53645e",linewidth=1)
for j,(group,label) in enumerate(cases):
    for delta,key,ink,name in [(-.14,winner,"#b3622b",tr("仅用验证选中策略","Selected only")),(.14,"sudden" if j==4 else "guarded","#0b7466",tr("先复核过往随机记录","Historical check"))]:
        d=report[group]["comparisons"][key+"-first"]["confirmed"]
        lo,hi=100*np.array(d["household_95"])
        ax.plot([lo,hi],[j+delta]*2,color=ink,linewidth=2)
        ax.scatter(100*d["delta"],j+delta,color=ink,s=42,label=name if j==0 else None,zorder=3)
        print(group,key,"五个独立种子的区间",np.round(d["seed_t_95"],4))
ax.set_yticks(range(5),[k for _,k in cases])
ax.invert_yaxis()
ax.legend(frameon=False,loc="upper center",bbox_to_anchor=(.5,-.11),ncol=2)
ax.set_title(tr("相对首次询问，每百位成员增加多少条有效确认？","Additional confirmations vs first opening per 100 members"),color="#1b3733",pad=15)
finish(fig)"""),
            md("""## 7　相同记忆和权限下比较目标、提醒意愿与时机

分数为预测概率与独立表态的均方误差，越低越好。没有明确评价的维度不计分。允许判为未知，影子建议仍然只来自本人明确设置。关注已确认遗漏的漏报和未知评价，不将本实验解释为真人收益。"""),
            code("""for group in ("test_time","test_new"):
    row=report[group]["arms"][winner]
    print(group,"  目标 / 提醒意愿 / 时机")
    for name,data in row["views"].items():
        print(name,[(key, round(data[key]["brier"],5), data[key]["n"],data[key]["missing"]) for key in ("goal","value","delay10")])
    print("漏报 / 已确认且可复核的遗漏",row["counts"]["missed"],row["counts"]["eligible_omissions"])
    print("明确不欢迎 / 影子建议有评价",row["counts"]["shadow_unwelcome"],row["counts"]["shadow_rated"])
print("开放队列单独比较。不同策略触达的人数不同。")
for arm in dict.fromkeys(["first",winner]):
    print(arm,report["test_open"]["arms"][arm]["counts"])"""),
            md("""## 8　导出汇总

只包含合成实验统计和版本。主实验与试跑使用不同的随机种子。若想从头再做一次，从第一格创建新目录。"""),
            code("""out=Path("omnispace-asking.json")
data=dict(pilot=QUICK_CHECK,version=read("version"),selection=selection,report=report,
          validation=read("dev/summary"),
          commitments=read("commitments"),cost={s:read(f"dev/{s}/cost") for s in read("version")["seeds"]})
out.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,sort_keys=True),encoding="utf-8")
print(out,out.stat().st_size,"bytes")"""),
        ]
    )
    return pack(cells, "OmniSpace-asking")
