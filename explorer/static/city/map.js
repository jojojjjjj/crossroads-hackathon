export async function render(ctx) {
  const {state, world} = ctx;
  const locate = state.locatePaperId || state.locate;
  const domainId = locate
    ? world.papers.find(paper => paper.id === locate)?.placement?.domainId
    : ctx.id || state.domainId;

  if (domainId) {
    const domain = world.domains.find(entry => entry.id === domainId);
    if (!domain) throw Object.assign(new Error('Unknown research area'), {status:404});
    ctx.setTitle(domain.label);
    const {renderDistrict} = await import('./district.js');
    return renderDistrict(ctx, domain);
  }
  if (locate) throw Object.assign(new Error('Paper has no registered location'), {status:404});
  const {renderAtlas} = await import('./world-atlas.js');
  return renderAtlas(ctx);
}
