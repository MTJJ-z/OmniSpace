"""Generate portable notebooks from the versioned, locally tested experiment code."""

from __future__ import annotations

import argparse
import base64
import hashlib
import tempfile
from pathlib import Path

import nbformat as nb
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "notebooks"
md = nb.v4.new_markdown_cell
code = nb.v4.new_code_cell


def pack(cells, title):
    for i, cell in enumerate(cells):
        cell.id = f"omni-{i:02}-{hashlib.sha256(cell.source.encode()).hexdigest()[:8]}"
    return nb.v4.new_notebook(
        cells=cells,
        metadata={
            "kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"},
            "colab": {"name": title + ".ipynb", "provenance": []},
        },
    )


def read(path):
    return (ROOT / path).read_text(encoding="utf8")


def extract(text, start=None, end=None):
    return text[text.index(start) if start else 0 : text.index(end) if end else None].strip()


def twins():
    mem = read("omni/memory.py")
    exp = read("experiments/twins.py")
    exp = "\n".join(line for line in exp.splitlines() if not line.startswith("from omni.memory"))
    return pack(
        [
            md("""# OmniSpace · 相同观测能分辨两种意图吗？

**结论与边界**　同一对家庭有完全相同的七晚历史和开播快照，目标相反。确定性无记忆分类器必须恰好答对一半，概率偏离 0.5 只会增大这组数据上的 Brier 分数。显式回答可以增加信息，过时的记忆也可能造成反向错误。

本实验仅用合成家庭。普通 CPU 即可，依次运行全部单元格。无需上传文件、挂载云盘、登录其他服务或提供凭证。末尾导出逐种子 JSON。图内用英文短标签以兼容默认运行时字体。"""),
            md("""## 情境与方法

比较当下快照、七晚时序、非线性树模型与小型神经网络。训练只使用合成家庭明确作答的意图。普通测试组与配对压力组是相互独立的新家庭。模型选择实验的封存测试集不参与这里的检查。

### 关键假设

- 每个种子生成 3,200 个训练家庭，约 60% 有明确回答。另有 768 个普通测试家庭和 384 对异常对照家庭。种子之间独立重建数据。
- 二元目标为洗完澡后是否希望立即停止取暖。已发生的关停与本人期望分开。
- 约 64% 的对子提供可以保存的历史回答，组内两户的回答时间相同。这里故意设定回答准确，另设偏好完全反转的极端情境。没有回复时保持未知。
- 仅为量化错误，未知取 0.50，明确回答按 0.95 或 0.05 计分。分类阈值为大于等于 0.50，覆盖率只计有适用记忆的户数。0.50 的强制分类不会触发任何真实操作。
- 一对家庭共享预测 p，其平均概率误差为 0.25 + (p − 0.5)²。即使普通测试准确率高于一半，这条下界也成立。"""),
            md("### 1　运行时与种子"),
            code(
                extract(exp, end="def synthetic_inputs")
                + """

runtime=type(get_ipython()).__module__
print("kernel",runtime,"Python",platform.python_version(),"NumPy",np.__version__,"scikit-learn",sklearn.__version__)
print("seeds", SEEDS)"""
            ),
            md("""## 数据

历史仅含过去七次观影的开播时间偏移、温度、洗浴间隔、占用、取暖、手动关停、介入、时间与可用标记。第八晚只见开播信息。对照组先生成一份现场，再复制，隐藏意图和配对号不会进入输入矩阵。"""),
            code(extract(exp, "def synthetic_inputs", "def inputs")),
            md("### 2　定义特征和可证伪的检查"),
            code(extract(exp, "def inputs", "def models")),
            code("""sample_train, _, twin_test, _ = cohort(SEEDS[0])
past, current, labels, inv_order = twin_test
print("training answers",len(sample_train[2]),"history",past.shape,"current",current.shape)
paired=inputs(past,current,True)[inv_order].reshape(N_PAIRS,2,-1)
assert np.array_equal(paired[:,0],paired[:,1])
try:
    paired_score(.1 + labels*.8,labels,inv_order)
except AssertionError:
    print("PASS  人为混入答案时，检查正确拒绝")
else:
    raise RuntimeError("泄漏检查失效")"""),
            md("### 3　四个训练候选与常数基线"),
            code(extract(exp, "def models", "def memory_predictions")),
            md("### 4　复用产品记忆逻辑，按成员、对象、版本、时间读取"),
            code(extract(mem, end="def ask")),
            code(extract(mem, "def ask", "def answer")),
            code(extract(mem, "def answer", "def clear_person")),
            md(
                "### 5　把历史答复交给策略，独立评分\n\n假设有过明确答复的家庭在第 3 天全部反转偏好，对比未重新核实和本人更新两个分支。只对有答复的家庭提供记忆。"
            ),
            code(extract(exp, "def memory_predictions", "def memory_scores")),
            code(extract(exp, "def memory_scores", "def run_twins")),
            md(
                "## 结果\n\n每个种子训练和评估一次，保存样本量、误报、漏报、概率误差、覆盖率与运行环境。"
            ),
            code(extract(exp, "def run_twins", "if __name__")),
            code("""result=run_twins()
result['kernel_module']=runtime
scores=summarize(result)
print("模型                     普通组准确率   配对准确率    配对 Brier")
for key in result['results'][0]['no_memory']:
    s=scores[key]
    print(f"{key:23} {s['ordinary_accuracy']:8.2%}     {s['twin_accuracy']:8.2%}       {s['twin_brier']:.4f}")"""),
            md(
                "### 6　常规分组和极端配对的差异\n\n左图为五个种子的均值及各次观测。右图只展示配对家庭。横轴从零起，Brier 越低越好。"
            ),
            code("""import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
from IPython.display import display
names=list(result['results'][0]['no_memory'])
short=['Constant','Snapshot · logit','7 nights · logit','7 nights · trees','7 nights · MLP']
def values(group,field):
    return np.array([[r['no_memory'][k][group][field] for r in result['results']] for k in names])
fig,axes=plt.subplots(1,2,figsize=(10,3.5),sharey=True,layout='constrained')
positions=np.arange(len(names))
for ax in axes:
    ax.set_axisbelow(True)
    ax.spines[:].set_visible(False)
    ax.grid(axis='x',color='#e1e8e6')
    ax.tick_params(length=0,pad=8)
for idx,group in enumerate(['ordinary','paired']):
    r=values(group,'accuracy')
    y=positions-.13+.26*idx
    shade=['#117563','#a55b30'][idx]
    axes[0].scatter(r.ravel(),np.repeat(y,len(SEEDS)),color=shade,alpha=.4,s=12)
    axes[0].scatter(r.mean(1),y,color=shade,s=44,marker=['o','s'][idx],label=['Ordinary','Paired'][idx])
axes[0].set(yticks=positions,yticklabels=short,xlim=(0,1),title='Goal classification accuracy')
axes[0].invert_yaxis()
axes[0].xaxis.set_major_formatter(ticker.PercentFormatter(1))
axes[0].legend(loc='lower left',frameon=False)
r=values('paired','brier')
axes[1].barh(positions,r.mean(1),height=.46,color='#508a83')
axes[1].scatter(r.ravel(),np.repeat(positions,len(SEEDS)),color='#123b36',s=13)
axes[1].axvline(.25,color='#ad5624',linestyle='--',label='Paired lower bound')
axes[1].set(xlim=(0,.41),title='Paired Brier score')
axes[1].legend(loc='lower right',bbox_to_anchor=(1,-.24),frameon=False)
fig.suptitle(f"Synthetic only   |   {len(SEEDS)} seeds, {N_PAIRS} matched pairs per seed",fontsize=12)
plt.close(fig)
display(fig)"""),
            md("### 7　保存、迟到、撤销和改口的同预算对照"),
            code("""cases=list(result['results'][0]['memory'])
print("条件                     有效覆盖率  强制分类准确率    Brier")
for key in cases:
    s=scores[key]
    print(f"{key:22} {s['coverage']:8.2%}     {s['accuracy']:8.2%}       {s['brier']:.4f}")
keys=['before_reply','after_reply','no_memory','new_member','new_binding','revoke','shift_unreported','shift_confirmed']
labels=['Before reply','Explicit reply','Memory removed','Other member','New binding','Revoked','Unreported reversal','Confirmed update']
fig,ax=plt.subplots(figsize=(9,4.4),layout='constrained')
r=np.array([[row['memory'][k]['accuracy'] for row in result['results']] for k in keys])
n=np.arange(len(keys))
ax.barh(n,r.mean(axis=1),height=.55,color=['#aabbb8','#187663','#aabbb8','#aabbb8','#aabbb8','#aabbb8','#b4502a','#187663'])
ax.scatter(r.ravel(),np.repeat(n,len(SEEDS)),color='#142f32',s=9)
for i,v in enumerate(r.mean(axis=1)): ax.text(max(r[i])+.025,i,f"{v:.1%}",va='center')
ax.set(yticks=n,yticklabels=labels,xlim=(0,1.02))
ax.axvline(.5,color='#1a3736',linestyle='--',linewidth=1)
ax.set_title("Paired stress test   |   forced-choice accuracy, synthetic households",pad=16)
ax.xaxis.set_major_formatter(ticker.PercentFormatter(1))
ax.spines[:].set_visible(False)
ax.tick_params(length=0,pad=6)
ax.invert_yaxis()
plt.close(fig)
display(fig)"""),
            md("""## 如何解读

成对家庭中，单看观测无法识别哪个家庭想关。能改善判断的是单独获取、且至今仍有效的回答。撤销、换人、换绑定以及未回复都应回到未知。偏好变化且未重新核对时要报告失败。极端反转刻意制造失配，不能用于推估真实家庭变心率。

这里没有测量提醒的因果价值。确认希望关停和欢迎提醒是两个目标，任何一项都不赋予执行权。"""),
            md(
                "### 8　导出运行证据\n\n结果写入运行时当前目录。Colab 中会尝试把 JSON 下载到当前浏览器，不涉及 Drive。"
            ),
            code("""path=Path('omnispace-twins.json')
path.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
assert json.loads(path.read_text(encoding='utf8'))==result
print("PASS  twin-controls",len(result["results"]),"seeds",path.name)
if runtime.startswith("google.colab"):
    from google.colab import files
    files.download(str(path))"""),
        ],
        "OmniSpace-twins",
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "runs/notebooks")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument(
        "--name", choices=["twins", "study", "rare", "asking", "rooms", "d2"], default="twins"
    )
    args = parser.parse_args()
    DEST.mkdir(exist_ok=True)
    if args.name == "twins":
        notebook = twins()
    else:
        if args.name == "d2":
            from d2book import build
        elif args.name == "rooms":
            from roombook import build
        elif args.name == "asking":
            from askbook import build
        elif args.name == "rare":
            from rarebook import build
        else:
            from studybook import build

        notebook = build(pack, md, code, read, ROOT)
    nb.validate(notebook)
    name = "OmniSpace-" + args.name
    nb.write(notebook, DEST / (name + ".ipynb"))
    if not args.execute:
        return
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        runner = NotebookClient(
            notebook, timeout=3600, kernel_name="python3", resources={"metadata": {"path": tmp}}
        )
        runner.execute()
        for f in Path(tmp).glob("omnispace-*.json"):
            (args.out / f.name).write_bytes(f.read_bytes())
    nb.validate(notebook)
    nb.write(notebook, args.out / (name + "-executed.ipynb"))
    figures = 0
    for cell in notebook.cells:
        for o in cell.get("outputs", []):
            if "image/png" in o.get("data", {}):
                figures += 1
                (args.out / f"{name}-{figures}.png").write_bytes(base64.b64decode(o.data["image/png"]))
            if "text" in o:
                print(o.text[:160])
    assert figures >= 2, figures
    print("validated", name, len(notebook.cells), "cells", figures, "figures")


if __name__ == "__main__":
    main()
