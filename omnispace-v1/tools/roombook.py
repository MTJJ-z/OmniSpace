"""Generate a self-contained CPU replication of the two-room study."""

from __future__ import annotations

import hashlib
import json
import sys


def build(pack, md, code, read, root):
    sys.path.insert(0, str(root))
    from experiments.rooms.ledger import SOURCES

    files = {key: read(key) for key in SOURCES}
    digests = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}
    cells = [
        md("""# OmniSpace · 两间浴室，哪些信号有用？

如果浴室 A 没有回报取暖状态，能否从相邻浴室、占用、用水和功率推断？同样的预测换一套电路能否成立？本实验从空目录生成独立家庭，在完全相同的合成记录上比较 17 种候选。

所有任务都预测浴室 A 的实际取暖状态。**不判断用户是否希望关机，也不决定是否提醒。** 全部记录均为合成，控制与通知次数固定为零。保持安静的条件下，家人或定时器依然可能改变状态。

一次运行需要 Python 3.12、CPU 版 PyTorch、NumPy、SciPy、scikit-learn 和 matplotlib。无网络请求或家庭数据。按顺序全部运行。默认完整训练，若只检查流程，可将第一个代码格的 QUICK_CHECK 改为 True。"""),
        md("""## 1　检查环境，准备独立工作目录

完整实验在每个种子内使用 384 户训练、128 户独立校准、各 192 户的同户后续及新户验证、各 192 户的同户后续及新户测试。各户在四季各有连续七晚。试跑使用两组单独的随机流、更少的家庭和训练步数。"""),
        code("""from pathlib import Path
from importlib.metadata import version
import gzip,hashlib,json,os,subprocess,sys,tempfile

QUICK_CHECK=False
assert sys.version_info>=(3,12) and __debug__
work=Path(tempfile.mkdtemp(prefix="omni-two-rooms-"))
run=work/"comparison"
versions={p:version(p) for p in ("numpy","scipy","scikit-learn","torch","matplotlib")}
print(sys.version.split()[0],versions)
def source(name,value):
    assert hashlib.sha256(value.encode()).hexdigest()==digests[name]
    path=work/name
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        assert path.read_bytes()==value.encode()
        return
    with path.open("xb") as fp:
        fp.write(value.encode())"""),
        md("""## 2　可检查的实验文件

下面逐个列出执行所需的模块。训练器仅接收当前可见观测、已核实训练标签与设备组合。同源副本、家庭编号、访客标记和评分分组不作输入。典型任务遮住两间浴室的取暖和功率全历史，其他时距可用当下真实可见的观测。"""),
        code("digests=" + json.dumps(digests, indent=2)),
    ]
    for key, value in files.items():
        assert "'''" not in value
        cells.append(code(f"# {key}\nsource({key!r}, r'''{value}''')"))
    cells.extend(
        [
            md("""## 3　先封存，再训练

训练、校准、验证和测试依次使用不同年份。两种节点粒度基于同一份解析后的观测。神经网络共用样本顺序和更新预算。普通组和多回路组的样本量相同，多回路组只给部分合成训练家庭换用另一种回路。

评估使用“典型、10 秒后、5 分钟后、30 分钟后、2 小时后”五项 Brier 误差等权平均。只给可核验结果打分。常规回路占 65%，低功率与共线占 35%，同户和新户等权，按种子等权。间歇供电留待最终测试。"""),
            code("""env={k:os.environ[k] for k in ("PATH","LANG","SYSTEMROOT","WINDIR","TMPDIR","TEMP","TMP") if k in os.environ}
env.update(OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1",PYTHONUTF8="1")
def run_stage(stage):
    args=[sys.executable,"-m","experiments.rooms",stage,"--root",str(run)]
    if QUICK_CHECK:args.append("--pilot")
    with subprocess.Popen(args,cwd=work,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as proc:
        for line in proc.stdout:
            print(line.rstrip(),flush=True)
        if proc.wait():raise RuntimeError("失败阶段 "+stage)
def get(name):
    return json.loads((run/(name+".json")).read_bytes())
run_stage("seal")
contract=get("contract")["value"]
assert contract["code"]==digests and contract["pilot"]==QUICK_CHECK
print("分区文件",len(get("sealed")["value"]["files"]))
print("配置",contract["design"],contract["seeds"])"""),
            code("""if not (run/"selection.json").exists():
    run_stage("dev")
    run_stage("lock")
locked=get("selection")["value"]
winner,audit=locked["choice"],locked["graph"]
print("验证优选",winner,"遮挡比较",audit,"影子组",locked["shadow"]["disabled"])
order=sorted(locked["ranking"],key=lambda k:(locked["ranking"][k]["score"],k))
print("候选                         常规      共线      综合")
for key in order:
    score=locked["ranking"][key]
    print(f"{key:24}",*(f"{score[k]:.6f}" for k in ("main","shifted","score")))
for key,a in locked["shadow"]["audits"].items():
    print(key,"节点节省",round(a["nodes_saved"],3),"实测提速",round(a["latency_saved"],3),"未通过项",a["rejected"])"""),
            md("""## 4　在查看任何测试结果前，写全所有预测

逐批核对模型身份、分区、情境、目标形状与取值范围。错换或缺少任意一份预测都应停止。散列值能帮助发现本机文件误改。最终结果只能用于报告。运行速度会随机器负载变化，精简图的影子筛选也可能因此变化。"""),
            code("""if not (run/"plan.json").exists():
    assert not (run/"opened.json").exists()
    run_stage("plan")
plan=get("plan")["value"]
assert plan["selection"]==hashlib.sha256((run/"selection.json").read_bytes()).hexdigest()
assert len(plan["files"])==len(contract["seeds"])*2*(len(order)+1)
print("批次数",len(plan["files"]))
if not (run/"complete.json").exists():run_stage("evaluate")
run_stage("verify")
report=json.loads(gzip.decompress((run/"final.json.gz").read_bytes()))
assert report["synthetic"] and report["commands"]==report["notifications"]==0
for name,part in report["groups"].items():
    print(name,part["homes"],"户",part["nights"],"晚")
    for arm in dict.fromkeys((winner,"trees",audit,"entity_gate","object_gate","persist")):
        values=part["results"][arm]
        print(arm,*(f"{values[case]['all']['macro']:.6f}" for case in ("main","shifted","cycling")))"""),
        ]
    )

    cells.extend(
        [
            md("""## 5　换一套功率回路会怎样？

按验证期综合误差排序。每一行展示常规、低功率共线和从未用于选择的间歇供电情境。只改变观测电路，不改变同一晚的取暖结果。图中损失越小越好，线段连接同一候选的最小值与最大值。"""),
            code("""from IPython.display import Image,display
import matplotlib.pyplot as plt
from matplotlib import font_manager
import io,numpy as np

fonts={f.name for f in font_manager.fontManager.ttflist}
font=next((f for f in ("Noto Sans CJK SC","Noto Sans CJK JP","Microsoft YaHei","PingFang SC","WenQuanYi Zen Hei") if f in fonts),None)
if font:plt.rcParams["font.family"]=font
plt.rcParams["axes.unicode_minus"]=False
def tr(cn,en):return cn if font else en
def finish(fig):
    f=io.BytesIO()
    fig.savefig(f,format="png",bbox_inches="tight",dpi=144,facecolor="white")
    plt.close(fig)
    display(Image(data=f.getvalue()))
def style(ax):
    ax.set_axisbelow(True)
    ax.grid(axis="x",color="#e1e9e4",lw=.8)
    for spine in ax.spines.values():spine.set_visible(False)
    ax.tick_params(length=0,labelsize=10,colors="#244441",pad=5)
groups=report["groups"]
cases=("main","shifted","cycling")
hits=groups["test_new"]["results"]
fig,axes=plt.subplots(1,2,sharey=True,figsize=(11.6,6.9),layout="constrained")
y=np.arange(len(order))
labels=[tr("常规","Original"),tr("低功率共线","Shared"),tr("间歇供电","Cycling")]
for ax,key,text in zip(axes,["test_time","test_new"],[tr("同户后续","Later dates"),tr("全新家庭","Unseen households")]):
    style(ax)
    out=groups[key]["results"]
    values=np.asarray([[out[m][mode]["all"]["macro"] for mode in cases] for m in order])
    ax.hlines(y,values.min(1),values.max(1),color="#77938f",lw=1.4)
    for i,color in enumerate(("#11685c","#bb5925","#4b67a1")):
        ax.scatter(values[:,i],y,c=color,label=labels[i],marker=["o","x","|"][i],s=[23,45,90][i],linewidths=1.6)
    ax.set(yticks=y,yticklabels=[n+(" *" if n==winner else "") for n in order])
    ax.set_xlabel(tr("五项平均 Brier 误差","Mean Brier score"))
    ax.set_title(text,loc="left",color="#174c44",pad=12)
    ax.legend(frameon=False,loc="upper right",fontsize=9)
axes[0].invert_yaxis()
fig.suptitle(tr("保留同一晚，改变电路   ·   合成留出组，星号为验证优选","Change the circuit only   |   Synthetic holdout, * validation choice"),x=.01,ha="left")
finish(fig)"""),
            md("""## 6　不能只看平均数

比较相同样本上两种候选的五项平均误差。负数表示左侧误差较低。先按每个种子单独汇总，再按种子等权。整户重采样 2,000 次保留每户所有日期。横线是整户配对 95% 区间，另列跨种子区间，两者回答的问题不同。比较项较多，未进行多重校正。"""),
            code("""pairs=groups["test_new"]["contrasts"]
rows=["trees_varied-trees","object_static-entity_static","object_weight-entity_weight","object_gate-entity_gate","object_gate-object_weight","entity_gate-entity_weight","object_static-object_local","object_gate_varied-object_gate","entity_gate_varied-entity_gate"]
fig,axes=plt.subplots(1,3,sharey=True,figsize=(12.5,5.0),layout="constrained")
y=np.arange(len(rows))
for ax,mode,label in zip(axes,cases,labels):
    style(ax)
    values=[pairs[p][mode] for p in rows]
    pts=np.array([v["delta"] for v in values])*1000
    bounds=np.array([v["home95"] for v in values])*1000
    ax.axvline(0,lw=1.1,color="#6b7976",linestyle="--")
    ax.hlines(y,bounds[:,0],bounds[:,1],color="#6b968b",lw=2)
    ax.scatter(pts,y,c=["#b95521" if t>0 else "#126753" for t in pts],s=24,zorder=3)
    ax.set(yticks=y,yticklabels=[p.replace("-"," − ") for p in rows])
    ax.set_title(label,loc="left",color="#174c44",pad=11)
    ax.set_xlabel(tr("误差差值 × 1,000","Difference × 1,000"))
    for key,v in zip(rows,values):
        print(mode,key,"Δ",round(v["delta"],6),"home95",np.round(v["home95"],6),"seed95",np.round(v["seed95"],6))
axes[0].invert_yaxis()
fig.suptitle(tr("全新家庭   ·   逐户配对，横线为 95% 区间","New households   |   Paired 95% household intervals"),x=.01,ha="left")
finish(fig)"""),
            md("""## 7　短时、长时和罕见分组

逐项列出固定 50% 概率门槛的误报、漏报、十箱 ECE、可核验和未知样本。另一个比较在看到核验前给每个种子的同组样本分配约 10% 离线复核名额。边界同分按比例分配。不使用这些数值向家人发消息。"""),
            code("""chosen=hits[winner]
for case in cases:
    print("电路",case,"分组 时刻 实开/已核验 未核验 误报 漏报 ECE 复核命中/名额")
    for group in ("all","meter_only","guest"):
        for task in ("typical","on10s","on5m","on30m","on2h"):
            r=chosen[case][group]["tasks"][task]
            b=r["review"]
            assert abs(b["hit"]+b["false_alarm"]+b["unknown"]-b["slots"])<1.e-5
            print(group,task,f"{r['fn']+r['tp']}/{r['n']}",r["missing"],r["fp"],r["fn"],round(r["ece"],4),f"{b['hit']:.1f}/{b['slots']}")
print("换机、移位和旧映射的配对差异")
for key,v in groups["test_new"]["interventions"][audit].items():
    print(key,round(v["delta"],6),np.round(v["home95"],6))"""),
            md("""## 8　检查遮挡，保留恢复路径

单边只去掉一个方向，成组会移走节点及其关联边。每层重新分配可用边的权重，所有边关闭时保留节点自身的信息。与原图相比误差增大为正。切掉 B 浴室也不能改变已登记的设备或能力。遇到设备变化或性能退化应恢复全图并复查。"""),
            code("""masks=groups["test_new"]["ablations"]
for key in ("meter","flow","second_room","second_sensors","both_meters","cross_bath","all"):
    def diff(group):
        return masks[key][group]["macro"]-masks["base"][group]["macro"]
    print(key,"Δ",*[f"{k}={diff(k):+.6f}" for k in ("all","winter","summer","guest","blackout")])
print("成本  训练秒  逐样本中位微秒  P95微秒  压缩字节  平均节点  平均有向边")
for m in order:
    v=report["cost"]["arms"][m]
    print(m,round(v["train_s"],2),round(v["latency"]["median_us"],1),round(v["latency"]["p95_us"],1),v["bytes"],v.get("nodes","-"),v.get("edges","-"))"""),
            md("""## 9　导出与独立复核

导出配置、候选分数、遮挡审查、锁定与计划文件的校验值、最终指标，以及所有开发期参数和预测数值的复现指纹。耗时和归档写入时间不参与数值指纹。输出保存在当前目录，不上传至任何服务。"""),
            code("""def values(directory):
    h=hashlib.sha256()
    count=0
    for path in sorted((run/directory).rglob("*.npz")):
        with np.load(path,allow_pickle=False) as arrays:
            for key in sorted(k for k in arrays if k!="_receipt"):
                a=arrays[key]
                h.update((path.relative_to(run).as_posix()+"/"+key).encode())
                h.update(a.tobytes())
                count+=a.size
    return {"sha256":h.hexdigest(),"values":count}
models={}
for path in sorted((run/"development").glob("*/*.json.gz")):
    entry=json.loads(gzip.decompress(path.read_bytes()))["value"]
    if "model" in entry:
        content=json.dumps(entry["model"],sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()
        models[path.relative_to(run).as_posix()]=hashlib.sha256(content).hexdigest()
payload={"contract":contract,"version":versions,"selection":plan["selection"],"plan":get("plan")["sha256"],"complete":get("complete")["value"],
         "weights":models,"predictions":{k:values(k) for k in ("development","forecasts")},"report":report}
dest=Path("omnispace-rooms.json")
dest.write_text(json.dumps(payload,ensure_ascii=False,separators=(",",":"),allow_nan=False),encoding="utf8")
assert json.loads(dest.read_bytes())==payload
print("PASS",dest.name,len(models),"models",payload["predictions"])"""),
        ]
    )
    return pack(cells, "OmniSpace-rooms")
