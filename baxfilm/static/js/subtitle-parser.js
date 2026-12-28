(function (root) {
  'use strict';

  function timestamp(value) {
    const parts = value.trim().replace(',', '.').split(':').map(Number);
    if (parts.some(function (part) { return !Number.isFinite(part); })) return NaN;
    if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
    if (parts.length === 2) return parts[0] * 60 + parts[1];
    return NaN;
  }

  function clean(text) {
    return text.replace(/\{[^}]*\}/g, '').replace(/<[^>]*>/g, '')
      .replace(/\\N|\\n/g, '\n').replace(/\|/g, '\n').trim();
  }

  function parse(text, name) {
    text = text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n');
    const cues = [];
    function add(start, end, content) {
      const body = clean(content);
      if (Number.isFinite(start) && Number.isFinite(end) && end > start && body) {
        cues.push({ start: start, end: end, text: body });
      }
    }
    if (/\.(ass|ssa)$/i.test(name) || /\[Script Info\]/i.test(text)) {
      text.split('\n').forEach(function (line) {
        if (!/^Dialogue:/i.test(line)) return;
        const fields = line.replace(/^Dialogue:\s*/i, '').split(',');
        if (fields.length < 10) return;
        add(timestamp(fields[1]), timestamp(fields[2]), fields.slice(9).join(','));
      });
    } else if (/\.sub$/i.test(name) && /^\{\d+\}\{\d+\}/m.test(text)) {
      text.split('\n').forEach(function (line) {
        const match = line.match(/^\{(\d+)\}\{(\d+)\}(.*)$/);
        if (match) add(Number(match[1]) / 25, Number(match[2]) / 25, match[3]);
      });
    } else {
      text.split(/\n\s*\n/).forEach(function (block) {
        const lines = block.split('\n');
        const index = lines.findIndex(function (line) { return line.includes('-->'); });
        if (index >= 0) {
          const times = lines[index].trim().split(/\s*-->\s*/);
          if (times.length === 2) add(timestamp(times[0]), timestamp(times[1].split(/\s+/)[0]), lines.slice(index + 1).join('\n'));
          return;
        }
        const sbv = lines[0].match(/^(\d+:\d{2}:\d{2}\.\d+),(\d+:\d{2}:\d{2}\.\d+)$/);
        if (sbv) add(timestamp(sbv[1]), timestamp(sbv[2]), lines.slice(1).join('\n'));
      });
    }
    return cues.sort(function (a, b) { return a.start - b.start; });
  }

  root.SubtitleParser = { parse: parse };
  if (typeof module !== 'undefined' && module.exports) module.exports = root.SubtitleParser;
})(typeof globalThis !== 'undefined' ? globalThis : window);
