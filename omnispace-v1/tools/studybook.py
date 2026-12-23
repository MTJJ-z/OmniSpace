"""Build a portable source-visible CPU notebook. No credentials or external inputs."""

from __future__ import annotations

import hashlib
import json
import sys


def build(pack, md, code, read, root):
    sys.path.insert(0, str(root))
    from experiments.protocol import required_code

    files = required_code()
    fingerprints = {key: hashlib.sha256(read(key).encode()).hexdigest() for key in files}
    cells = [
        md("""# OmniSpace · 七晚观影的状态、意图和提醒价值

**要检验的问题**　把观测按 Object 聚合，能否比 Entity 级图或轻量树模型更好地预测状态？加入已经确认的记忆或偏好预测头，能否在相同提问次数下同时改善目标判断、减少不恰当介入？

所有家庭、传感器、设备响应与人的回答均由本地随机流生成。普通 CPU 可运行。无需挂载 Drive、读取账号或调用设备。依次执行全部单元格。完整轮包含五个神经网络种子。若只验证代码，可在第一格将 QUICK_CHECK 改为 True，此时结果不参与正式比较。

本笔记本用新的临时目录复验同一方案。前半段逐文件写出随附的 Python 代码，校验无误后从空目录开始训练。无需外部数据文件或下载模型。不安装系统软件。默认 Colab 环境需有 Python 3.12+、NumPy、SciPy、scikit-learn、PyTorch、matplotlib、threadpoolctl。运行时版本差异可能影响结果。最后导出 JSON，不含账号或路径。"""),
        md("## 1　确认运行环境"),
        code("""import hashlib, json, os, platform, subprocess, sys, tempfile
from pathlib import Path
from importlib.metadata import version

QUICK_CHECK = False
runtime = type(get_ipython()).__module__
assert sys.version_info >= (3, 12), "Python 3.12+ required"
libraries = {k: version(k) for k in ["numpy", "scipy", "torch", "scikit-learn", "matplotlib", "threadpoolctl"]}
print("kernel", runtime, "Python", platform.python_version(), libraries)
work = Path(tempfile.mkdtemp(prefix="omnispace-synthetic-"))
for folder in ("omni", "experiments"):
    (work / folder).mkdir()
    (work / folder / "__init__.py").touch()

def source(name, contents):
    if name not in checksums or hashlib.sha256(contents.encode()).hexdigest() != checksums[name]:
        raise ValueError(name)
    (work / name).write_bytes(contents.encode())"""),
        md("""## 2　模型与数据约定

每户只滚动本户的历史。九个状态问题等权，概率按 Brier，时长按分钟误差除以 120。典型取暖从所有时间步隐藏答案及相关仪表。未来任务只核对已走过的一条分支。意图不等于关停行为。沉默不提供评价标签。确认偏好按成员、场景和绑定检索，不能成为控制许可。

下面的源码来自本地版本库。不含网络请求、硬件接口、服务凭证或任何家庭记录。"""),
        code("checksums = " + json.dumps(fingerprints, indent=2)),
    ]
    for name in files:
        content = read(name)
        assert "'''" not in content
        cells.append(code(f"# {name}\nsource({name!r}, r'''{content}''')"))
    cells.extend(
        [
            md("""## 3　建立合成家庭与封存分区

训练和后续时段使用同一批家庭，不同日期互斥。冷启动验证与冷启动测试分别使用另外两批家庭。生成器先写出所有分区，训练器只能读取开发分区。先检查日期与家庭划分。"""),
            code("""assert all(hashlib.sha256((work/k).read_bytes()).hexdigest()==v for k,v in checksums.items())
environment = dict(os.environ, OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1")
study = work / "runs" / "replication"

def execute(module,*args):
    result=subprocess.run([sys.executable,"-m",module,*args,"--root",str(study)],
                          cwd=work,env=environment,text=True,capture_output=True)
    if result.returncode:
        print(result.stdout[-1600:],result.stderr[-2000:])
        result.check_returncode()
    return result.stdout

def read(name):
    return json.loads((study / (name+".json")).read_bytes())

flags = ["--pilot"] if QUICK_CHECK else []
if not (study/"splits/manifest.json").exists():
    execute("experiments.seal",*flags)
manifest=read("splits/manifest")
print(manifest["design"])
for k,v in manifest["partitions"].items():
    print(k, v["families"], "homes", v["count"],"windows",v["time_days"])"""),
            md("""## 4　训练、校准、验证和消融

图候选有相同的批次和更新预算。每个随机种子训练 7 个神经模型，另训练 8 个确定性基线。校准只拟合在训练后的独立时间段。按时序验证和新家庭验证的平均状态损失选择，没有用最终测试做选择。逐条移去 17 条图关系并做成组遮挡。标记成本时区分训练器与可移植推理。此步耗时最长。"""),
            code("""log = execute("experiments.develop",*flags)
val=read("validation")
ablation=read("dev-ablations")
assert len(val["models"]) == 15 and not (study/"opened.json").exists()
print("validation selection",val["best"])
for key in val["rank"]:
    d=val["models"][key]
    print(f"{key:16} {d[d['mode']]['mean']:.6f}   {d['mode']:11}  n={len(d['seeds'])}")"""),
            md("""### 检查传感器和关系贡献

各点是动态 Object 图移除输入后的损失变化。正值表示缺少该输入时变差。训练关系权重和遮挡差值不能当成因果解释。"""),
            code("""import numpy as np
import matplotlib.pyplot as plt
from IPython.display import display
%matplotlib inline

def finish_plot(fig):
    plt.close(fig)
    display(fig)

d=ablation["models"]["object_gate"]
keys=["input:observed","input:related","input:bath","input:climate","input:earlier_nights","group:all","group:cross_room"]
fig,ax=plt.subplots(figsize=(9,3.8),layout="constrained")
for offset,key,label,c in [(-.14,"val_time","Later days","#00776d"),(.14,"val_unseen","New homes","#9250ae")]:
    change=[d[key]["trials"][k]["delta"][0] for k in keys]
    ax.scatter(change,np.arange(len(keys))+offset,label=label,color=c,s=42)
ax.axvline(0,color="#57616e",lw=1)
ax.set_yticks(range(len(keys)),[k.replace("_"," ") for k in keys])
ax.invert_yaxis()
ax.set_xlabel("Change in state loss after masking")
ax.set_title("Validation   /   Object graph sensitivity",loc="left")
ax.legend(frameon=False)
ax.spines[["right","top"]].set_visible(False)
finish_plot(fig)"""),
            md("""## 5　同预算询问与独立偏好头

固定状态模型后分别训练已确认目标、明确提醒评价和偏好时机。使用相同的询问记录，对照 Agent、确认记忆、增加预测头的表现。已确认设置优先。两个提问时点策略各有相同预算，每户本轮至多询问一次。这里没有真实提醒或发令。"""),
            code("""print(execute("experiments.study","policy",*flags))
arms=read("dev-policy")
for part,d in arms.items():
    print(part,"matched",d["matched"])
    for arm,record in d["arms"].items():
        q=record["inquiries"]
        print(arm, q["unique_confirmations"],"/",q["attempts"],"confirmed",q["late_outside"],"out of window")
        assert q["sent"]==q["commands"]==0"""),
            md("""## 6　锁定并开封一次

先记录源代码、选型和模型、校验值与预算，再做最终评估。若中断，可用原路径和未修改的代码恢复。完成后只校验结果。不同笔记本运行属于同一协议的复验，不可重复当作独立样本。"""),
            code("""if not (study/"selection.json").exists():
    print(execute("experiments.study","lock",*flags))
plan=read("selection")
assert plan["sources"]==checksums and plan["state"]==val["best"]
print("Locked",plan["state"],"diagnostic",plan["diagnostic_head"])
if not (study/"completed.json").exists():
    print(execute("experiments.study","evaluate",*flags)[-850:])
print(execute("experiments.study","verify",*flags))
test=read("evaluation/results")
policies=read("evaluation/heads-and-policy")
assert test["selected"]==plan["state"]"""),
        ]
    )

    cells.extend(
        [
            md("""## 7　复核选型与失败样本

按验证顺序展示，不能根据测试排序重挑。两个分区分别按家庭重采样，差值区间跨过 0 时不宣称一种表示更好。正式结果和小样本冒烟运行不得合并。"""),
            code("""names=val["rank"]
fig,axes=plt.subplots(1,2,figsize=(12,5.8),layout="constrained",gridspec_kw={"width_ratios":[1.4,1]})
ax=axes[0]
for offset,k,label,c in [(-.14,"test_time","Later days","#00776d"),(.14,"test_unseen","New homes","#9250ae")]:
    values=[test["scores"][m]["primary"][k]["mean"] for m in names]
    ax.scatter(values,np.arange(len(names))+offset,label=label,s=29,color=c)
ax.set_yticks(range(len(names)),[m.replace("_"," ") for m in names])
ax.invert_yaxis()
ax.set_title("State loss   /   lower is better",loc="left")
ax.legend(frameon=False)
ax=axes[1]
for i,k in enumerate(["test_time","test_unseen"]):
    arms=policies[k]["arms"]
    for offset,arm,c in [(-.16,"fixed","#00776d"),(.16,"active","#9250ae")]:
        q=arms[arm]["inquiries"]
        ratio=q["unique_confirmations"]/max(1,q["attempts"])
        ax.bar(i+offset,ratio,width=.28,color=c,label=arm if i==0 else None)
        ax.text(i+offset,ratio+.02,f"{q['unique_confirmations']}/{q['attempts']}",ha="center",fontsize=9)
ax.set_xticks([0,1],["Later days","New homes"])
ax.set_ylim(0,1.16)
ax.set_title("Confirmed replies / invitations",loc="left")
ax.legend(frameon=False,ncols=2)
for ax in axes:
    ax.spines[["right","top"]].set_visible(False)
fig.suptitle(("Pilot" if QUICK_CHECK else "Synthetic holdout")+"    ·    Selection fixed before evaluation",fontweight="bold")
finish_plot(fig)"""),
            code("""selected=test["scores"][plan["state"]]
print("primary",plan["state"],round(selected["mean"],6))
for task in ("self30m","on2h","reopen2h","duration2h"):
    print(task)
    for part,measurement in selected["tasks"][task].items():
        print(" ",part,{key:round(value,4) for key,value in measurement.items() if key in ["n","fp","fn","ece","mae_min","loss"]})
for part,out in policies.items():
    print(part,"equal question counts",out["matched"])
    for name,runs in out["arms"]["fixed"]["methods"].items():
        loss=lambda t: np.mean([r["declared"][t].get("loss") for r in runs if r["declared"][t].get("loss") is not None])
        print(f"{name:18} goal={loss('goal'):.4f} value={loss('value'):.4f} ratings={runs[0]['declared']['value']['n']}")"""),
            md("""## 8　导出本次记录

误报和漏报按 0.5 阈值统计。稀有事件可能出现只预测阴性的退化，低平均损失不能代替召回。评价只来自已送达且明确作答的事件，存在选择偏差。对未发生的分支仅作外推。内部候选和正式提醒许可分开。没有实物验证。

在 Colab 会尝试将 JSON 下载到当前浏览器。在其他内核只写入本地工作目录。"""),
            code("""out=Path("omnispace-study.json")
payload={"runtime":runtime,"python":platform.python_version(),"libraries":libraries,
         "pilot":QUICK_CHECK,"manifest":manifest,"plan":plan,"validation":val,
         "opened":read("opened"),"completed":read("completed"),"assessment":test,
         "policy":policies,"ablation":read("evaluation/ablation"),"audit":read("audit")}
out.write_text(json.dumps(payload,ensure_ascii=False,allow_nan=False),encoding="utf-8")
assert json.loads(out.read_bytes())["plan"]["sources"] == checksums
print("PASS",runtime,plan["state"],test["splits"],out.name,hashlib.sha256(out.read_bytes()).hexdigest())
if runtime.startswith("google.colab"):
    from google.colab import files
    files.download(str(out))"""),
        ]
    )
    return pack(cells, "OmniSpace-study")
