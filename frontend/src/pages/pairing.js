import {api} from '../api.js';
import {field, formValues, h, replace, select} from '../dom.js';
import {languages} from '../labels.js';
import {sourceTerm, store} from '../store.js';
import {cueLine} from '../components/cue.js';
import {empty, feedback, noteBoard, withBusy} from '../components/notes.js';
import {rightsBadge, ticket, title} from '../components/ticket.js';

const when = (iso) => new Date(iso).toLocaleString('zh-CN',
  {month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit'});

export async function pairingPage() {
  [store.terms, store.pairs] = await Promise.all([api.terms(), api.pairs()]);
  const hint = store.pairSuggestion;
  const messages = feedback();
  const lines = h('div', {id: 'mappings-list'});
  const preview = h('div', {className: 'pair-preview'});
  const desk = h('section', {className: 'noteboard'});
  const options = store.terms.map((row) => [row.code, row.code + ' · ' + row.show_cue]);
  const originals = select('origin_code', options, hint?.origin_code ?? 'ZH-WATER');
  const translations = select('target_code', options, hint?.target_code ?? 'EN-WATER');
  let scanId = hint?.scan_id ?? null;
  function inspect() {
    replace(preview, [originals.value, translations.value].map((code) => {
      const term = sourceTerm(code);
      return term && cueLine(term, rightsBadge(term));
    }));
  }

  for (const control of [originals, translations]) {
    control.addEventListener('change', () => {
      scanId = null;
      inspect();
    });
  }

  const form = h('form', {onSubmit: (event) => {
    event.preventDefault();
    withBusy(event, messages, async () => {
      const pair = await api.approve({...formValues(form), scan_id: scanId});
      store.pairSuggestion = null;
      store.pairs = await api.pairs();
      renderPairs();
      await refreshDesk();
      messages.success(pair.origin_code + ' 已映射至 ' + pair.target_code +
        '。草稿词单随即采用新译，旧复核任务作废，新映射重新排队待复核。');
    });
  }},
    field('原语词', originals), field('目标语词', translations),
    field('批注依据', h('textarea', {name: 'note', rows: 3, minlength: 2, maxlength: 100, required: true,
      placeholder: '说明口述时长、语义和授权的核验结果'})),
    h('button', {type: 'submit'}, '签审映射'));

  function renderPairs() {
    replace(lines, store.pairs.length ? store.pairs.map((pair) => h('article', {className: 'pair-note'},
      h('div', {className: 'slip-meta'}, h('span', {}, pair.origin_code + ' → ' + pair.target_code), rightsBadge(pair)),
      h('div', {}, h('p', {className: 'source-phrase'}, pair.origin_text),
        h('p', {className: 'target-phrase'}, pair.target_text)),
      h('footer', {}, ticket(languages[pair.target_language]), h('span', {}, pair.note), h('small', {}, '审签 ' + pair.approver)))) :
      empty('从相似候选选一条对应表达，或手工填写原语和目标语。'));
  }

  async function refreshDesk() {
    const board = await api.reviewBoard();
    const mine = board.mine;
    const summary = h('div', {className: 'tag-row'},
      board.queue.length ? board.queue.map((row) => ticket(
        languages[row.target_language] + ' · 待派 ' + row.waiting + (row.claimed ? ' · 复核中 ' + row.claimed : ''),
        row.waiting ? 'ready' : 'neutral')) : ticket('各语种暂无待派复核'));
    const inHand = mine && h('article', {className: 'pair-note'},
      h('div', {className: 'slip-meta'},
        h('span', {}, mine.origin_code + ' → ' + mine.target_code),
        ticket('时限 ' + when(mine.deadline), 'ready')),
      h('div', {}, h('p', {className: 'source-phrase'}, mine.origin_text),
        h('p', {className: 'target-phrase'}, mine.target_text)),
      h('footer', {}, ticket(languages[mine.target_language]), h('span', {}, mine.pair_note),
        h('small', {}, '审签 ' + mine.approver)),
      h('form', {onSubmit: (event) => {
        event.preventDefault();
        withBusy(event, messages, async () => {
          const result = await api.submitReview(mine.id, formValues(event.target).note);
          messages.success(result.applied
            ? mine.origin_code + ' → ' + mine.target_code + ' 的复核已交回结单。'
            : '该任务已被收回或作废，复核意见仅留存记录，不再结单。');
          await refreshDesk();
        });
      }},
        field('复核意见', h('textarea', {name: 'note', rows: 2, minlength: 2, maxlength: 100, required: true,
          placeholder: '核对语义、口述时长与许可后留下结论'})),
        h('button', {type: 'submit'}, '交回复核')));
    const claimButton = !mine && store.session.user.role === 'reviewer' &&
      h('button', {type: 'button', onClick: (event) => withBusy(event, messages, async () => {
        const task = await api.claimReview();
        messages.success('已领取 ' + task.origin_code + ' → ' + task.target_code + ' 的复核，请在时限内交回。');
        await refreshDesk();
      })}, '领取下一条复核');
    const records = board.records.length > 0 && h('div', {}, h('h3', {}, '复核记录'),
      board.records.map((entry) => h('article', {className: 'pair-note'},
        h('div', {className: 'slip-meta'},
          h('span', {}, entry.origin_code + ' → ' + entry.target_code),
          ticket(entry.applied ? '已结单' : '仅留存', entry.applied ? 'ready' : 'blocked')),
        h('footer', {}, ticket(languages[entry.target_language]), h('span', {}, entry.note),
          h('small', {}, entry.reviewer + ' · ' + when(entry.submitted_at))))));
    replace(desk, h('h2', {}, '复核派单'), summary, inHand, claimButton, records);
  }

  inspect();
  renderPairs();
  await refreshDesk();
  return h('div', {}, title('第三幕 · 逐句签审', '映射批注', '原词在同一目标语种只保留一条生效映射。批准替换后旧批注留在历史中，新映射重新排队等待复核。'),
    messages.host,
    h('div', {className: 'three-four'}, h('section', {}, h('h2', {}, '已审核映射'), lines),
      h('aside', {}, noteBoard('对照原稿', preview),
        store.session.user.role === 'reviewer' && noteBoard('签审替换', hint && h('p', {className: 'small'}, '来自候选 #' + hint.scan_id), form))),
    desk);
}
