/* 卫途 · 岗位高级筛选与专业匹配规则
   加载顺序：core.js → filters.js → 页面脚本
   原则：匹配规则只做文本/代码层面的相近判定，不代表招聘方最终审核结论。 */
'use strict';

/* 公卫专业代码规则：学硕 / 专硕 / 本科，含常见相近专业 */
const MAJOR_RULES = {
  '公共卫生与预防医学': {
    code: ['1004', 'A1004', '0779', 'Z0001'],
    "本科": ['100401', '100402', '100403', '100404', '100405', '100406'],
   相近: ['预防医学', '公共卫生', '流行病与卫生统计学', '劳动卫生与环境卫生学', '营养与食品卫生学',
          '儿少卫生与妇幼保健学', '卫生毒理学', '军事预防医学', '卫生检验与检疫']
  },
  '临床医学': {
    code: ['1002', 'A1002', '1051', 'A1051'],
   本科: ['100201', '100202', '100203'],
   相近: ['临床医学', '临床医学（学术）', '临床医学（专业）', '内科学', '外科学', '全科医学']
  },
  '护理学': {
    code: ['1011', 'A1011', '1054', 'A1054'],
   本科: ['101101', '101102'],
   相近: ['护理学', '护理', '助产学', '老年护理']
  },
  '医学技术': {
    code: ['1010', 'A1010', '1055'],
   本科: ['101001', '101002', '101003', '101004'],
   相近: ['医学检验技术', '医学影像技术', '眼视光学', '康复治疗学', '口腔医学技术']
  },
  '药学': {
    code: ['1007', 'A1007', '1055'],
   本科: ['100701', '100702'],
   相近: ['药学', '药物制剂', '临床药学', '药理学']
  },
  '中医学与中药学': {
    code: ['1005', 'A1005', '1008', 'A1008'],
   本科: ['100501', '100801'],
   相近: ['中医学', '中药学', '针灸推拿学', '中西医结合']
  },
  '统计学与数据科学': {
    code: ['0714', 'A0714', '0252'],
   本科: ['071201', '071202', '080910'],
   相近: ['统计学', '应用统计学', '数理统计', '生物统计学', '数据科学与大数据技术']
  }
};

/* 专业代码匹配：返回是否命中及命中类别 */
function majorMatch(text, key) {
  const r = MAJOR_RULES[key];
  if (!r || !text) return { hit: false, via: '' };
  const s = String(text);
  for (const c of r.code) if (s.indexOf(c) > -1) return { hit: true, via: '专业代码 ' + c };
  for (const c of r.本科) if (s.indexOf(c) > -1) return { hit: true, via: '本科专业代码 ' + c };
  for (const n of r.相近) if (s.indexOf(n) > -1) return { hit: true, via: '相近专业 ' + n };
  return { hit: false, via: '' };
}

/* 从自由文本中推断结构化标签，不修改原始数据，只用于筛选 */
function inferTags(j) {
  const raw = [j.title, j.org, j.major, j.employment, j.note, j.salary, j.type].filter(Boolean).join(' ');
  return {
    fresh: /应届|2026届|2027届|毕业生|择业期/.test(raw),
    experienced: /工作经验|年以上|工作年限|从业经历/.test(raw) && !/不限工作经验|无工作经验要求/.test(raw),
    certified: /执业医师|医师资格证|护士执业|护师|资格证|执业资格/.test(raw),
    compiled: /事业编制|纳入编制|有编制|人员控制总量|参公/.test(raw),
    noncompiled: /无编制|非编|劳务派遣|合同制|项目聘用|编外/.test(raw),
    longterm: /长期|常年|长期有效|招满/.test(raw),
    salaryLow: /(\d{3,6})\s*[-~至到]\s*(\d{3,6})/.exec(raw)
  };
}

/* 判断是否在报名期：有明确截止日且未过期 */
function isOpen(j) {
  const d = (typeof daysLeft === 'function') ? daysLeft(j.deadline) : null;
  return d !== null && d !== undefined && d >= 0;
}

window.WeituFilters = { MAJOR_RULES, majorMatch, inferTags, isOpen };
