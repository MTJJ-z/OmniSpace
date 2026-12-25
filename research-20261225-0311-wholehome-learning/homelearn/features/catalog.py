"""Stable, typed names for model inputs. This is also the vocabulary seen by the feature agent."""

import numpy as np

from homelearn.contracts import DAY
from homelearn.observations import AsOf

RAW = {
    "outdoor": ("outside.station.temp", "室外温度"),
    "wall": ("bedroom.air.wall", "卧室墙温"),
    "living": ("living.air.temp", "客厅温度"),
    "humidity": ("bedroom.air.rh", "卧室相对湿度"),
    "co2": ("bedroom.air.co2", "卧室二氧化碳"),
    "dust": ("bedroom.air.pm25", "卧室细颗粒物"),
    "voc": ("bedroom.air.voc", "卧室挥发物"),
    "lux": ("bedroom.light.lux", "卧室照度"),
    "noise": ("bedroom.sound.db", "卧室声音强度"),
    "window": ("bedroom.window.open", "卧室窗户打开"),
    "curtain": ("bedroom.curtain.open", "卧室窗帘打开"),
    "people": ("home.occupancy.people", "全屋人数"),
    "guests": ("home.occupancy.guests", "客人数"),
    "exercise": ("home.occupancy.exercise", "近期运动"),
    "price": ("home.tariff.price", "当前电价"),
    "budget": ("home.tariff.budget", "家庭月电费预算"),
    "spend": ("home.meter.rolling30", "近三十日已用电费"),
    "today": ("home.meter.base_cost", "当日其他负载电费"),
    "net": ("home.meter.net", "家庭净功率"),
    "weekday": ("home.calendar.weekday", "星期，周一为零"),
    "workday": ("home.calendar.workday", "工作日"),
    "remote": ("home.calendar.remote", "居家办公"),
    "holiday": ("home.calendar.holiday", "节假日"),
    "sun": ("outside.station.sun", "太阳辐射"),
    "wind": ("outside.station.wind", "风速"),
    "rain": ("outside.station.rain", "降水量"),
    "humidity_out": ("outside.station.rh", "室外相对湿度"),
    "cooking": ("kitchen.hob.on", "厨房烹饪"),
    "showering": ("bath.shower.on", "有人淋浴"),
    "tv": ("living.tv.on", "电视播放"),
    "computer": ("study.computer.on", "电脑使用"),
    "washer": ("balcony.washer.on", "洗衣机运行"),
    "ev": ("home.ev.connected", "电动车接入"),
    "ventilation": ("living.ventilator.on", "新风工作"),
    "kitchen_temp": ("kitchen.air.temp", "厨房温度"),
    "bath_rh": ("bath.air.rh", "浴室湿度"),
    "water": ("home.water.flow", "当前用水量"),
    "network": ("living.router.clients", "联网设备数"),
    "pv": ("home.pv.generation", "光伏功率"),
    "battery": ("home.battery.soc", "储能电量"),
    "dryer": ("balcony.dryer.on", "干衣机运行"),
    "light": ("living.light.on", "客厅灯开启"),
    "purifier": ("living.purifier.on", "净化器开启"),
    "fridge": ("kitchen.fridge.temp", "冰箱温度"),
    "hood": ("kitchen.hood.on", "油烟机运行"),
    "vacuum": ("living.vacuum.on", "扫地机器人运行"),
    "door": ("entry.contact.open", "入户门开"),
    "study_lux": ("study.light.lux", "书房照度"),
    "music": ("living.audio.on", "音箱播放"),
    "kitchen_pm": ("kitchen.air.pm25", "厨房细颗粒物"),
}
DERIVED = {
    "indoor": "卧室温度",
    "temp_age": "室温读数滞后步数",
    "hour": "当前时刻（小时）",
    "season": "年周期余弦（七月附近为正）",
    "phase": "年周期正弦",
    "trend": "当前室温减最近一小时均温",
    "out_mean": "过去24小时室外均温",
    "guest_rate": "过去一周有访客时段占比",
    "occupancy_hour": "近一小时平均人数",
    "pressure": "月度用电费用与预算之比",
    "swing": "室内外温差",
    "distance": "室温距23度的绝对值",
    "weekday_cos": "星期周期余弦",
    "weekday_sin": "星期周期正弦",
}
VOCABULARY = {**{k: v for k, (_, v) in RAW.items()}, **DERIVED}
INPUTS = {k for k, _ in RAW.values()} | {
    "home.calendar.day_of_year",
    "bedroom.air.temp",
    "bedroom.thermometer.temp",
}
CORE = ("indoor", "outdoor", "humidity", "hour", "season")
RICH = (
    *CORE,
    "price",
    "guests",
    "exercise",
    "weekday",
    "swing",
    "workday",
    "pressure",
    "wall",
    "trend",
    "out_mean",
    "guest_rate",
    "distance",
    "people",
    "weekday_cos",
    "weekday_sin",
    "today",
    "budget",
)
DISTRACTORS = (
    "fridge",
    "washer",
    "tv",
    "door",
    "hood",
    "network",
    "study_lux",
    "vacuum",
    "music",
    "pv",
    "dryer",
    "battery",
    "ev",
    "bath_rh",
    "kitchen_pm",
    "water",
    "light",
    "sun",
    "computer",
    "rain",
)


def calculate(snapshot: AsOf):
    features = {name: snapshot.latest(key) for name, (key, _) in RAW.items()}
    temp, age, _ = snapshot.temperature
    year = (snapshot.latest("home.calendar.day_of_year") - 204) * np.pi * 2 / 365
    week = features["weekday"] * np.pi * 2 / 7
    guests = snapshot.history("home.occupancy.guests", 7 * DAY)
    count = np.isfinite(guests).sum(axis=1)
    features.update(
        indoor=temp,
        temp_age=age,
        hour=(snapshot.times % DAY) / 6,
        season=np.cos(year),
        phase=np.sin(year),
        trend=temp - snapshot.mean("bedroom.air.temp", 6),
        out_mean=snapshot.mean("outside.station.temp", DAY),
        guest_rate=np.divide(
            (guests > 0).sum(axis=1), count, out=np.full(len(count), np.nan), where=count >= DAY
        ),
        occupancy_hour=snapshot.mean("home.occupancy.people", 6),
        pressure=features["spend"] / np.maximum(1, features["budget"]),
        swing=temp - features["outdoor"],
        distance=np.abs(temp - 23),
        weekday_cos=np.cos(week),
        weekday_sin=np.sin(week),
    )
    if set(features) != VOCABULARY.keys():
        raise KeyError("feature catalog mismatch")
    return features
