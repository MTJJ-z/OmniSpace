"""Self-contained reproduction and visual checks for the randomized D2 study."""

from __future__ import annotations

import hashlib
import json
import sys


def build(pack, md, code, read, root):
    sys.path.insert(0, str(root))
    from experiments.d2.ledger import SOURCES

    files = {name: read(name) for name in SOURCES}
    signatures = {name: hashlib.sha256(text.encode()).hexdigest() for name, text in files.items()}
    cells = [
        md("""# OmniSpace · 21:05 要不要提醒？

电视开播五分钟，浴室无人，取暖还开着。把提醒留给哪一次？这本笔记本训练十个候选中需要拟合的模型，用两个验证组选择策略，再用五个最终组对照估计与模拟留底。所有家庭、回答、用电状态和消息送达均为虚构。没有控制或通知通道。

**主要结论看每位成员复查后两小时累计取暖时间的变化。** 用户是否欢迎、是否符合当晚目标各有独立证据。沉默没有标签。若记录只包含安静一侧、选择概率未知或覆盖太弱，不能推断提醒价值。

在已安装所列依赖的 Python 3.12 CPU 环境依次运行。无需账号、网盘或任何输入文件。本次使用五个正式种子。若只检查安装，可先将 QUICK_CHECK 改为 True。试跑使用两批独立样本。"""),
        md("## 1　核对本地环境和源码"),
        code("""from pathlib import Path
from importlib.metadata import version
import sys,subprocess,os,json,hashlib,tempfile
QUICK_CHECK=False
assert sys.version_info>=(3,12) and __debug__
scratch=tempfile.TemporaryDirectory(prefix="omnisp-d2-")
work=Path(scratch.name)
run=work/"trial"
versions={p:version(p) for p in ("numpy","scipy","scikit-learn","threadpoolctl","matplotlib")}
print(sys.version.split()[0],versions)
def source(name,text):
    assert hashlib.sha256(text.encode()).hexdigest()==digests[name]
    path=work/name
    path.parent.mkdir(exist_ok=True,parents=True)
    with path.open("xb") as f:f.write(text.encode())"""),
        code("digests=" + json.dumps(signatures, indent=2)),
    ]
    for path, text in files.items():
        assert "'''" not in text
        cells.append(code(f"# {path}\nsource({path!r},r'''{text}''')"))
    cells.extend(
        [
            md(
                "## 2　固定规则并选择候选\n\n"
                + read("experiments/d2/README.md").split("## 复现流程")[0].split("\n\n", 1)[1]
            ),
            code("""env={k:os.environ[k] for k in ("PATH","LANG","SYSTEMROOT","WINDIR","TMPDIR","TEMP","TMP") if k in os.environ}
env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1",PYTHONUTF8="1")
def stage(name):
    cmd=[sys.executable,"-m","experiments.d2",name,"--root",str(run)]
    if QUICK_CHECK:cmd.append("--pilot")
    sub=subprocess.run(cmd,env=env,cwd=work,text=True,capture_output=True)
    print(sub.stdout.strip())
    if sub.returncode:
        print(sub.stderr[-1600:])
        sub.check_returncode()
def get(name):return json.loads((run/(name+".json")).read_bytes())
stage("seal")
assert get("version")["code"]==digests
stage("fit")
selection=get("selection")
winner=selection["winner"]
for k,v in selection["diagnostics"].items():print(k,round(v["minutes"],3),v["exclusions"])
print("锁定候选",winner)"""),
            md("""## 3　提交选择后读单一分支

每个候选看到相同的当前快照。较晚的机会不能影响较早的决定。只有保存所有候选的计划和预测后，才读取每次随机选择的一个结果。下表看的是估计值。取暖时间差为正表示更短。0 表示没有差异。"""),
            code("""stage("commit")
stage("evaluate")
obs=get("observed")
key=winner if winner!="quiet" else "agent"
if winner=="quiet": print("没有候选满足筛选条件。以下仅展示记忆基线。")
for group,row in obs.items():
    a=row["arms"][key]
    print(group,"计划尝试",a["planned"],"人次","实际抽到提醒",a["assigned"],"模拟送达",a["reached"],a["ratings"][-1])
    print("额外丢失读数时，估计范围",a["outage"]["reduction"])
print("无覆盖等情况",obs["test_new"]["refusals"])"""),
            md("""## 4　只在模拟器中核对两条路径

打开每次机会的安静和提醒两个结果，并复算已保存的逐步选择。安静时本来会开多久，现在可以直接检查。真实家庭无法同时观察两条路径。图中每个点对应策略在同一合成样本上的平均变化，横线是按家庭聚类的近似 95% 区间。"""),
            code("""stage("unseal")
stage("verify")
truth=get("oracle")
assert all(r["truth"]["mean"]==0 for r in truth["test_null"]["arms"].values())
import numpy as np
import matplotlib.pyplot as plt
from matplotlib import font_manager, ticker
fonts={f.name for f in font_manager.fontManager.ttflist}
face=next((f for f in ("Noto Sans CJK SC","Noto Sans CJK JP","Microsoft YaHei","PingFang SC","WenQuanYi Zen Hei") if f in fonts),None)
if face:plt.rcParams["font.family"]=face
plt.rcParams.update({"axes.unicode_minus":False,"text.color":"#18353c","axes.labelcolor":"#18353c","xtick.color":"#46626a","ytick.color":"#18353c","font.size":11})
def tr(cn,en):return cn if face else en
def polish(ax):
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0,pad=7)
    ax.grid(axis="x",color="#dae4e4",linewidth=.75,zorder=0)
    ax.set_axisbelow(True)
ink="#17454d"
teal="#127462"
orange="#b45328"
grey="#829ba0"
names={"first":"首次机会","uniform":"均匀抽签","agent":"记忆规则","usual":"安静时长","quick":"提醒后时长","appraisal":"评价模型","linear":"线性差值","trees":"两组树模型","dr":"交叉拟合","aware":"兼顾评价"}
groups=["test_time","test_new","test_shift","test_null","test_open"]
labels=[tr(zh,en) for zh,en in zip(["同户后期","全新家庭","情境改变","零效应","现场拦截"],["Later","New","Shift","Null","Blocked"])]
arms=list(names)
def label(k):return tr(names[k],k)+("  *" if winner==k else "")
def forest(ax,values):
    y=np.arange(len(values))
    estimate=np.array([e["mean"] for e,t,n in values])
    ci=np.array([e["household_95"] for e,t,n in values])
    ax.errorbar(estimate,y,xerr=np.abs(ci.T-estimate),fmt="o",color=teal,capsize=3,label=tr("校正估计","Adjusted"),zorder=3)
    ax.scatter([t for e,t,n in values],y-.14,color=ink,marker="D",s=26,label=tr("模拟留底","Simulator"),zorder=4)
    ax.scatter([n for e,t,n in values],y+.14,color=orange,marker="x",s=38,label=tr("直接均值差","Naive"),zorder=4)
    ax.axvline(0,color=grey,lw=1)
    ax.set_xlabel(tr("每位成员少开取暖的分钟数","Minutes of heating avoided per member"))
    ax.invert_yaxis()
    polish(ax)
def item(group,k):
    a=obs[group]["arms"][k]
    return a["estimates"]["effect"],truth[group]["arms"][k]["truth"]["mean"],a["naive"]
fig,axes=plt.subplots(1,2,figsize=(13.2,6.4))
fig.subplots_adjust(left=.12,right=.97,top=.76,bottom=.14,wspace=.39)
forest(axes[0],[item("test_new",k) for k in arms])
axes[0].set_yticks(range(len(arms)),[label(k) for k in arms])
forest(axes[1],[item(g,key) for g in groups])
axes[1].set_yticks(range(5),labels)
axes[0].set_title(tr("全新家庭   ·   每人选择一次","New households   /   One proposal each"),loc="left",pad=14)
axes[1].set_title(tr("五组复核   ·   ","Five groups   /   ")+label(key),loc="left",pad=14)
fig.suptitle(tr("21:05 的一次尝试，能少开多久？","What changes after one reminder attempt?"),x=.035,ha="left",y=.97,fontsize=18,weight="bold")
fig.legend(*axes[0].get_legend_handles_labels(),loc="upper right",bbox_to_anchor=(.99,.977),ncol=3,frameon=False)
fig.text(.035,.845,tr("合成试验   /   复查后 120 分钟，包含重开。横线为按户计算的 95% 区间。星号为预选策略。","Synthetic   /   120 min including restarts. Household 95% intervals. * Validation choice."),color="#46626a")
plt.close(fig)
display(fig)"""),
            md("""## 5　已送达的人中，谁没有评价？

左边只看全新家庭中抽到提醒并已送达的记录。右边每行都针对同一组送达者。圆点是明确作答者中的认可比例，菱形是在模拟器中对所有这些送达者逐个核对的结果。线段将未答者全部算作负评或全部算作好评，表示缺测范围。它不表示抽样误差。"""),
            code("""fig,(left,right)=plt.subplots(1,2,figsize=(13.2,5.75))
fig.subplots_adjust(left=.09,right=.96,top=.77,bottom=.22,wspace=.37)
rows=obs["test_new"]["arms"][key]["ratings"]
yy=np.arange(len(rows))
base=np.zeros(len(rows))
for f,t,c in zip(["helpful","bothered","unknown"],[tr("有用","Helpful"),tr("打扰","Bothered"),tr("未评价","Unrated")],[teal,orange,"#dee8ea"]):
    counts=np.array([row[f] for row in rows])
    left.barh(yy,counts,left=base,color=c,label=t,height=.56)
    for y,x,n in zip(yy,base,counts):
        if n>max(sum(counts)*.04,max(r["unknown"] for r in rows)*.065):
            left.text(x+n/2,y,str(n),ha="center",va="center",color=ink if f=="unknown" else "white",fontsize=10)
    base+=counts
left.set_xlim(0,base.max())
left.set_yticks(yy,[str(row["hours"])+" h" for row in rows])
left.invert_yaxis()
left.set_xticks([])
left.set_title(tr("全新家庭   ·   随时间增加的证据","New homes   /   As feedback arrives"),loc="left",pad=15)
left.legend(ncol=3,frameon=False,loc="upper center",bbox_to_anchor=(.5,-.10))
for i,g in enumerate(groups):
    r=obs[g]["arms"][key]["ratings"][-1]
    n=r["rated"]+r["unknown"]
    vals=truth[g]["arms"][key]
    right.plot([r["helpful"]/n,1-r["bothered"]/n],[i,i],linewidth=4,color="#c9dadb",solid_capstyle="round",zorder=1)
    right.scatter(vals["explicit_rate"],i,marker="o",s=62,color=orange,zorder=2,label=tr("答复者","Rated") if i==0 else "")
    right.scatter(vals["actual_delivery_rate"],i,marker="D",s=40,color=ink,zorder=3,label=tr("模拟留底","Simulator") if i==0 else "")
right.set_yticks(range(len(labels)),labels)
right.invert_yaxis()
right.set_xlim(0,1)
right.xaxis.set_major_formatter(ticker.PercentFormatter(1))
right.legend(ncol=2,frameon=False,loc="upper center",bbox_to_anchor=(.5,-.10))
right.set_title(tr("认可比例   ·   72 小时后仍有未知","Approval   /   Still unknown after 72 h"),loc="left",pad=15)
polish(left)
polish(right)
fig.suptitle(tr("已评价的人能代表全部送达者吗？","Can respondents stand in for everyone reached?"),x=.035,ha="left",y=.97,fontsize=18,weight="bold")
fig.text(.035,.85,tr("合成送达   /   ","Synthetic delivery   /   ")+label(key)+tr("。右图横线为缺测范围，未按选择概率加权。",". Ranges reflect missing feedback. Unweighted."),color="#46626a")
plt.close(fig)
display(fig)"""),
            md("""## 6　留存证据

这里只能回答在这台模拟器和预先定义的情境下得到什么结果。请同时比较认可、负评、未知、关后重开、失去现场条件和回应机制变化。学习到的时机不能成为权限。

输出包括版本、五组完整报告和每一份权重与计划的摘要。训练目录为临时目录，关闭内核后可能被清除。若需完整文件请在关闭内核前另存。"""),
            code("""results={k:get(k) for k in ("version","selection","validation","observed","oracle","locked-commit")}
results["models"]={k:v for k,v in get("locked-fit")["artifacts"].items() if k.startswith("models/")}
dest=Path("omnispace-d2.json")
data=json.dumps(results,allow_nan=False,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()
if dest.exists():
    if dest.read_bytes()!=data:
        dest=Path("omnispace-d2-"+hashlib.sha256(data).hexdigest()[:12]+".json")
if not dest.exists():
    with dest.open("xb") as f:f.write(data)
assert dest.read_bytes()==data
print("PASS",winner,len(results["models"]),"seed models",dest.name)
print("临时试验目录",run)"""),
        ]
    )
    return pack(cells, "OmniSpace-d2")
