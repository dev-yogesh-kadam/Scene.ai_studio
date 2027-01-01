import { describe, expect, it } from 'vitest';
import { detailsOf, modelOf, plainModelName, ratioOf, resolutionLabel, type Item } from './item';
import item913 from './item913.fixture.json';

const base: Item = { id: 1, name: 'Fox', kind: 'video', workflow: 'video/minimax_h3', filename: 'fox.mp4', created: 0 };

describe('the details the viewer shows', () => {
  it('says a result made past a content filter on another model (Task 54)', () => {
    const said = 'Made with Pika H3 Flex, because FastH3 refused it (its content filter flagged the clip)';
    const rows = Object.fromEntries(detailsOf({ ...base, context: { content_filter: said } }));
    expect(rows['Content filter']).toBe(said);
    expect(Object.fromEntries(detailsOf(base))['Content filter']).toBeUndefined();
  });

  it('says the shape beside the size, as people say it', () => {
    expect(ratioOf(720, 1280)).toBe('9:16');
    expect(ratioOf(1920, 1080)).toBe('16:9');
    expect(ratioOf(1366, 768)).toBe('16:9'); // near enough
    expect(ratioOf(1024, 1024)).toBe('1:1');
    expect(ratioOf(2400, 1000)).toBe('2.4:1');
    expect(ratioOf(0, 100)).toBe('');
    const rows = Object.fromEntries(detailsOf({ ...base, context: { width: 720, height: 1280 } }));
    expect(rows.Resolution).toBe('720 × 1280 · 9:16');
  });

  it('names who made it only when told, and an upload says so instead of a model', () => {
    expect(Object.fromEntries(detailsOf(base))['Made by']).toBeUndefined();
    expect(Object.fromEntries(detailsOf(base, { madeBy: 'Bob' }))['Made by']).toBe('Bob');
    const upload = Object.fromEntries(detailsOf({ ...base, workflow: 'upload/file' }));
    expect(upload.Source).toBe('Uploaded');
    expect(upload.Model).toBeUndefined();
    expect(Object.fromEntries(detailsOf({ ...base, workflow: 'upload/link' })).Source).toBe('Uploaded');
  });
});

// Item 913 of the live studio (Task 16): a copy of its settings, context and summary, its prompt replaced. Its job ran
// an older workflow of several models, so its options hold a choice for every model.

const fixture = (): Item => ({
  ...(item913 as unknown as Item),
  created: Date.parse(item913.created) / 1000,
  project_name: 'Festive reels',
  cost: 30,
});

describe('the info panel shows only true facts (Task 16)', () => {
  it('item 913 gives exactly the expected rows, in order', () => {
    const item = fixture();
    const made = new Date(item.created * 1000);
    expect(detailsOf(item)).toEqual([
      ['Type', 'Video'],
      ['Model', 'Seedance 2.5'],
      ['Resolution', '720p · 720 × 1280 · 9:16'],
      ['Length', '6 s'],
      ['Sound', 'On'],
      ['References', 'Ivory saree model, Mustard saree model, Ivory zari saree, Mustard gold saree'],
      ['Project', 'Festive reels'],
      ['Date', made.toLocaleDateString([], { dateStyle: 'long' })],
      ['Time', made.toLocaleTimeString([], { timeStyle: 'short' })],
      ['Render time', expect.any(String)],
      ['Credits', '3'], // Task 8: 30 stored units are 3 credits
      ['File', 'Diya_together_20261113_151953.mp4 · 4.2 MB'],
      ['Generation ID', '913'],
      ['Job ID', '5204055f7cf3'],
    ]);
  });

  it('no label twice, and no empty, None or undefined value', () => {
    const item = fixture();
    item.settings = {
      ...item.settings,
      chosen: [
        ['Model', 'Seedance 2.5'],
        ['Quality', 'High'],
        ['Quality', 'Low'],
        ['Style', 'None'],
      ],
      details: [
        ['Steps', 30],
        ['Steps', 20],
        ['Note', null],
        ['Strength', 'undefined'],
      ],
    };
    item.context = { ...item.context, seed: null, audio: true };
    const rows = detailsOf(item, { owner: true, madeBy: 'Asha' });
    const labels = rows.map(([k]) => k);
    expect(new Set(labels).size).toBe(labels.length);
    for (const [, v] of rows) expect(v).not.toMatch(/^(|none|null|undefined)$/i);
    const facts = Object.fromEntries(rows);
    expect(facts.Quality).toBe('High');
    expect(facts.Steps).toBe('30');
    expect(facts.Sound).toBe('On'); // measured on the file, before any option
    expect(labels).not.toContain('Style');
    expect(labels).not.toContain('Note');
  });

  it('writes a resolution once: 720, "720", "720p", "2K", "4K"', () => {
    expect(resolutionLabel(720)).toBe('720p');
    expect(resolutionLabel('720')).toBe('720p');
    expect(resolutionLabel('720p')).toBe('720p');
    expect(resolutionLabel('2k')).toBe('2K');
    expect(resolutionLabel('4K')).toBe('4K');
    expect(resolutionLabel(null)).toBe('');
    expect(resolutionLabel('None')).toBe('');
    const row = (context: Item['context']) => Object.fromEntries(detailsOf({ ...base, context })).Resolution;
    expect(row({ resolution: 720, width: 1280, height: 720 })).toBe('720p · 1280 × 720 · 16:9');
    expect(row({ resolution: '720p', width: 720, height: 1280, orientation: '' })).toBe('720p · 720 × 1280 · 9:16');
    expect(row({ resolution: '4K', width: 3840, height: 2160 })).toBe('4K · 3840 × 2160 · 16:9');
    // no width and height: what is known
    expect(row({ resolution: 1080, orientation: 'portrait' })).toBe('1080p · Portrait');
    expect(row({ resolution: '480' })).toBe('480p');
  });

  it("an older job keeps an ordinary option, never another model's switches", () => {
    const rows = Object.fromEntries(
      detailsOf({
        ...base,
        summary: 'MiniMax H3 · 720p · 16:9',
        settings: {
          workflow_title: 'Generation video (generation server)',
          options: {
            model: 'h3',
            quality: 'high',
            shape_2: 'r16x9',
            resolution_3: '480p',
            upscale_1: 'on',
            duration: '6',
            seed: '42',
          },
        },
        context: { width: 1280, height: 720, resolution: 720 },
      }),
    );
    expect(rows.Model).toBe('MiniMax H3');
    expect(rows.Quality).toBe('High');
    expect(Object.keys(rows).some((k) => /shape|_\d|upscale|duration|seed/i.test(k))).toBe(false);
  });

  it('a new job shows the options saved with it, and the Shape row only when the ratio is not known', () => {
    const settings = {
      model_name: 'Seedance 2.6',
      workflow_title: 'Seedance 2.6',
      chosen: [
        ['Model', 'Seedance 2.6'],
        ['Resolution', '720p'],
        ['Shape', '9:16'],
        ['Sound', 'With sound'],
      ] as [string, string][],
    };
    const known = Object.fromEntries(detailsOf({ ...base, settings, context: { width: 720, height: 1280 } }));
    expect(known.Model).toBe('Seedance 2.6');
    expect(known.Resolution).toBe('720p · 720 × 1280 · 9:16');
    expect(known.Shape).toBeUndefined();
    expect(known.Sound).toBe('With sound');
    const unknown = Object.fromEntries(detailsOf({ ...base, settings }));
    expect(unknown.Resolution).toBe('720p');
    expect(unknown.Shape).toBe('9:16');
  });

  it('an upload: its source, its file without folders, no model', () => {
    const rows = Object.fromEntries(
      detailsOf({ ...base, workflow: 'upload/file', filename: 'Project 4/Module 1/beach.mp4', size: 2_500_000 }),
    );
    expect(rows.Source).toBe('Uploaded');
    expect(rows.Model).toBeUndefined();
    expect(rows.File).toBe('beach.mp4 · 2.5 MB');
  });

  it('an item with nothing but a name gives what is known and nothing made up', () => {
    const rows = detailsOf({ name: 'Bare' } as unknown as Item);
    expect(rows).toEqual([]);
    const plain = detailsOf({
      id: 7,
      name: 'Bare',
      kind: 'image',
      workflow: 'image/x',
      filename: 'bare.png',
      created: 0,
    });
    expect(plain).toEqual([
      ['Type', 'Image'],
      ['File', 'bare.png'],
      ['Generation ID', '7'],
    ]);
  });

  it("the model's plain name: no note on where it runs, never an id", () => {
    expect(plainModelName('Seedance 2.5 (generation server)')).toBe('Seedance 2.5');
    expect(plainModelName('FLUX.2 Klein 9B (distilled)')).toBe('FLUX.2 Klein 9B (distilled)');
    expect(modelOf(fixture())).toBe('Seedance 2.5');
    // the summary's first part is used only when it is the chosen model's label
    expect(
      modelOf({ workflow: 'video/g', summary: '720p · 6 s', settings: { options: { model: 'seedance_2_5' } } }),
    ).toBe('');
    expect(modelOf({ workflow: 'video/minimax_h3', settings: {} })).toBe('');
    // an id unlike its label: the label at the head of the summary, never the workflow's title
    const hailuo = {
      workflow: 'video/generation_video',
      summary: 'MiniMax Hailuo 02 · 768p · 16:9 · 6 s',
      settings: { workflow_title: 'Seedance 2.5 (generation server)', options: { model: 'hailuo_02' } },
    };
    expect(modelOf(hailuo)).toBe('MiniMax Hailuo 02');
    // a summary that starts with a size: no model is known, so no Model row
    const sized = { ...hailuo, summary: '720p · 9:16 · 6 s' };
    expect(modelOf(sized)).toBe('');
    const rows = Object.fromEntries(detailsOf({ ...base, ...sized }));
    expect(rows.Model).toBeUndefined();
    expect(modelOf({ ...hailuo, summary: '9:16 · 6 s' })).toBe('');
    expect(modelOf({ ...hailuo, summary: '6 s' })).toBe('');
    // an edit (a cut, a trim): no model made it
    expect(
      Object.fromEntries(detailsOf({ ...base, workflow: 'edit/assemble', settings: { workflow_title: 'Final cut' } }))
        .Model,
    ).toBeUndefined();
  });
});
