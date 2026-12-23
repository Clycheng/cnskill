// 影片里的数字都来自一次真实拆书：站内收录的《Obviously Awesome》Skill，记录见 docs/仓颉拆解.md。
export const KINDS = [
  { name: "方法", count: 44, color: "#0a84ff" },
  { name: "原则", count: 74, color: "#ff6a13" },
  { name: "案例", count: 52, color: "#26c04f" },
  { name: "反例", count: 49, color: "#ff2d55" },
  { name: "术语", count: 29, color: "#9b51f5" },
];
export const METHODS = ["定位前置检查", "两种定位", "定位画布", "市场类别", "替代方案", "定位流程", "讲故事之前", "独特属性", "价值主题", "定位诊断", "目标细分", "定位复查", "内容主题", "定位打法", "团队分歧"];
/** 37 道触发题各测两轮，共 74 次。 */
export const TESTS = 74;
export const RESULT = "实际任务第一轮通过 29/31，没通过的两项已经改进。";

/** 每一幕从 from 开始。 */
export const SCENES = [
  { from: 0, title: "把书里的方法，教给 AI。", text: "Skill 是写给 AI 的做事说明。给 CNskill 一本书、一段视频，或者写一句需求，它就能帮你做一份。" },
  { from: 0.1, title: "先把资料读完。", text: "以《Obviously Awesome》为例，找来 23\u00a0份介绍它的公开资料，约 31\u00a0万字符，从头读到尾。" },
  { from: 0.27, title: "找出 248 条线索。", text: "方法、原则、案例、反例和术语，分成五类来找。" },
  { from: 0.445, title: "留下 15 个方法。", text: "每一条都回到资料里核对，有依据、能照着做的才留下。" },
  { from: 0.635, title: "合成一个 Skill。", text: "每个方法都写清楚什么时候用、怎么做，以及什么时候不该用。" },
  { from: 0.78, title: "最后，用题目考一遍。", text: "" },
] as const;
