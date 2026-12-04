/* 卫途 · 岗位高级筛选规则
   加载顺序：core.js → filters.js → 页面脚本
   原则：只做文本层面的示意性判断，不代表招聘方最终审核结论。

   2026-12-05：专业匹配从「学科名关键词」改为「学科代码 → 二级学科」的归类，
   规则表与筛选入口统一放在 core.js（MAJOR_CODES / majorTags / majorHit / MAJOR_GROUPS），
   这里不再保留第二套规则，避免两套口径同时存在、页面与筛选各说各话。 */
'use strict';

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

window.WeituFilters = { inferTags, isOpen };
