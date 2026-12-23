"""Build a stand-alone, CPU-only replication of the locked two-hour study."""

from __future__ import annotations

import hashlib
import json
import sys


def build(pack, md, code, read, root):
    sys.path.insert(0, str(root))
    from experiments.rare.locked import SOURCES

    files = {key: read(key) for key in SOURCES}
    digests = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in files.items()}
    cells = [
        md("""# OmniSpace · 两小时后还在取暖吗？

原实验按概率 0.5 分类，未能检出新家庭中两小时后还在取暖的正例。这个问题不同于“是否再次开启”或“是否值得提醒”。这次用独立生成的合成家庭，比较两种观察方式。

1. 固定 0.5 分类时，漏掉多少正例，误报多少次？
2. 每户每七晚只有一次离线复核机会时，哪种方法挑出的正例多？未核实的结果仍消耗额度，单列缺测。**没有任何提醒或控制。**

在 Colab 或 Jupyter 中使用普通 CPU，全部运行。无需登录其他服务、联网取数、上传家庭记录、安装设备组件或挂载 Drive。首次运行将代码写进新的临时目录。若要重复全部流程，请从第一格开始建立另一份空目录。"""),
        md("## 1　环境与完整性"),
        code("""import hashlib, json, os, platform, subprocess, sys, tempfile
from pathlib import Path
from importlib.metadata import version

QUICK_CHECK = False # 置为 True 仅运行另外两批规模更小的流程测试
assert sys.version_info >= (3, 12)
runtime = type(get_ipython()).__module__
packages = {p: version(p) for p in ("numpy","scipy","scikit-learn","matplotlib","threadpoolctl")}
print("kernel",runtime,"Python",platform.python_version(),packages)
work = Path(tempfile.mkdtemp(prefix="omnispace-rare-"))
for folder in ("omni","experiments"):
    (work / folder).mkdir()
    (work / folder / "__init__.py").touch()
(work / "experiments/rare").mkdir()
def source(name, text):
    assert name in digests and hashlib.sha256(text.encode()).hexdigest()==digests[name]
    (work / name).write_bytes(text.encode())"""),
        md("""## 2　随附源码

这些单元只写入本实验的源文件。各户历史单独滚动。可见输入仅有观测张量和选择时的分支。未来是否又开、设备是否响应以及提醒是否送达都不能直接作为输入。分路径模型用已核验的再开记录作训练目标，应用时用预测概率加权。"""),
        code("digests = " + json.dumps(digests, indent=2)),
    ]
    for key, value in files.items():
        assert "'''" not in value
        cells.append(code(f"# {key}\nsource({key!r}, r'''{value}''')"))
    cells.extend(
        [
            md("""## 3　生成和封存

正式实验使用五个独立合成人群。每批 640 户的后续日期用于同户验证与测试，另有各 224 户用于新家庭验证和测试。采用同一个生成器，跨家庭并不代表跨生成器泛化。校验只能发现误改。"""),
            code("""assert all(hashlib.sha256((work / k).read_bytes()).hexdigest()==v for k,v in digests.items())
run = work / "trial"
env = dict(os.environ, OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
def execute(action):
    args=[sys.executable,"-m","experiments.rare",action,"--root",str(run)]
    if QUICK_CHECK:
        args.append("--pilot")
    p=subprocess.run(args,cwd=work,env=env,text=True,capture_output=True)
    if p.returncode:
        print(p.stdout[-1000:],p.stderr[-2000:])
        p.check_returncode()
    print(p.stdout[-700:])
def read(name):
    return json.loads((run / (name+".json")).read_bytes())
execute("prepare")
print(read("cohorts"))"""),
            md("""## 4　同预算训练和锁定

每种方法使用相同分区。树方法各最多 56 轮，分路径树拆成 18、19、19 轮。预算按每户每七晚恰好一次计算，仅用于离线取样。复核门槛从校准段计算，选择当晚不查看未来分数或答案。先按时序和新家庭验证等权，保留 Brier 与最优差距不超过 0.00035 的模型，再按每次额度已核实的命中数排序。"""),
            code("""execute("dev")
assert not (run / "opened.json").exists()
execute("lock")
selection=read("selection")
selected=selection["choice"]["selected"]
print("validation choice",selected,"lowest Brier",selection["choice"]["lowest_brier"])
for item in selection["choice"]["ranked"]:
    print(item["name"],f'{item["brier"]:.6f}',f'{item["hits"]:.2%}',item["eligible"])"""),
            md("""## 5　最终测试

只评估已固化的 10 个方法，不用测试结果重新选型。固定阈值和等额复核的任务不同。下表依次列出有效样本、正例、固定阈值命中、复核额度、复核命中、复核误报、复核漏报、复核缺证。"""),
            code("""if not (run / "completed.json").exists():
    execute("evaluate")
execute("verify")
report=read("results")
assert selected==report["selected"]
for split in ("test_time","test_unseen"):
    print(split)
    for method,line in report[split]["overall"].items():
        r=line["review"]
        print(method,line["known"],line["positives"],line["half"]["tp"],r["slots"],r["tp"],r["fp"],r["fn"],r["missed_evidence"])"""),
            md("## 6　误报代价与不确定性"),
            code("""from IPython.display import display, Image
import numpy as np
import matplotlib.pyplot as plt
import io

def finish(fig):
    buffer=io.BytesIO()
    fig.savefig(buffer,format="png",dpi=145,bbox_inches="tight",facecolor="#ffffff")
    plt.close(fig)
    display(Image(data=buffer.getvalue()))

order=[row["name"] for row in selection["choice"]["ranked"]]
fig,axes=plt.subplots(1,2,figsize=(11,4.8),sharey=True,layout="constrained")
for ax,split,title in zip(axes,("test_time","test_unseen"),("Later days","Unseen homes")):
    rows=report[split]["overall"]
    left=np.zeros(len(order))
    for field,color,legend in [("tp","#127d73","Verified hit"),("fp","#e7b67b","False positive"),("missed_evidence","#c9d2dd","Unknown")]:
        v=np.array([100*rows[k]["review"][field]/rows[k]["review"]["slots"] for k in order])
        ax.barh(range(len(order)),v,left=left,color=color,height=.65,label=legend)
        left+=v
    ax.set_yticks(range(len(order)),[name+(" *" if name==selected else "") for name in order])
    ax.set_xlim(0,100)
    ax.set_xlabel("Share of charged reviews (%)")
    ax.set_title(title,loc="left",fontsize=13)
    ax.spines[["top","right","left"]].set_visible(False)
axes[0].invert_yaxis()
fig.legend(*axes[1].get_legend_handles_labels(),loc="outside lower center",ncol=3,frameon=False)
fig.suptitle("One offline review per seven nights   /   synthetic data   /   * validation choice",x=0,ha="left",weight="bold")
finish(fig)"""),
            md(
                """图中比较同一合成人群与同一批家庭的差异。按人群、再按家庭成组重采样，保留每户所有日期。横轴单位为百分**点**。区间包含零时，这次比较不足以证明哪种模型更好。未对多重比较进行校正。"""
            ),
            code("""fig,ax=plt.subplots(figsize=(9,4.2),layout="constrained")
labels=list(report["test_time"]["paired"])
ax.axvline(0,color="#697c80",lw=1,ls="--")
for split,color,offset,title in [("test_time","#2f6394",-.14,"Later days"),("test_unseen","#147a6a",.14,"Unseen homes")]:
    lines=[report[split]["paired"][k]["verified_per_slot"] for k in labels]
    y=np.arange(len(labels))+offset
    ax.hlines(y,[100*v["low"] for v in lines],[100*v["high"] for v in lines],color=color,linewidth=2)
    ax.scatter([100*v["delta"] for v in lines],y,c=color,s=32,label=title)
ax.set_yticks(np.arange(len(labels)),labels)
ax.invert_yaxis()
ax.set_title(f"{selected} minus reference   /   hit rate per slot",loc="left",weight="bold")
ax.set_xlabel("Difference in percentage points    ·    paired 95% interval")
ax.spines[["left","right","top"]].set_visible(False)
ax.legend(loc="upper center",bbox_to_anchor=(.5,-.18),frameon=False,ncol=2)
finish(fig)"""),
            md(
                "## 7　导出结果\n\n生成文件只包含合成实验的汇总、源码校验值和运行版本。下载开关默认关闭。"
            ),
            code("""payload=dict(runtime=runtime,python=platform.python_version(),packages=packages,quick=QUICK_CHECK,selection=selection,results=report,completed=read("completed"))
target=Path("omnispace-rare.json")
target.write_text(json.dumps(payload,sort_keys=True,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
print(target.name, payload["completed"])
DOWNLOAD=False
if DOWNLOAD and runtime.startswith("google.colab"):
    from google.colab import files
    files.download(str(target))"""),
        ]
    )
    return pack(cells, "OmniSpace-rare")
