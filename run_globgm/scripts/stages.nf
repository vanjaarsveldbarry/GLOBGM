process preprocess_inputs {
  publishDir "${params.output}/preprocess_inputs", mode: 'link', pattern: '{*.nc,fields}'
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    val c
    path tools, stageAs: 'tools/*'
  output:
    path 'subbasins.nc', emit: subbasins
    path 'd_top_2.nc', emit: d_top_2
    path 'fields', emit: fields
    path '*.log'
  script:
  def cfg = "'${groovy.json.JsonOutput.toJson(c)}'"
  """
  python tools/make_subbasins.py ${cfg} subbasins.nc > make_subbasins.log 2>&1 \\
    || { tail -n 40 make_subbasins.log >&2; exit 1; }
  python tools/make_d_top_2.py ${cfg} d_top_2.nc > make_d_top_2.log 2>&1 \\
    || { tail -n 40 make_d_top_2.log >&2; exit 1; }
  python tools/make_fields.py ${cfg} fields > make_fields.log 2>&1 \\
    || { tail -n 40 make_fields.log >&2; exit 1; }
  """
}

process map_glob {
  publishDir params.output, mode: 'link', pattern: 'datamap'
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    val c
    path cat
    path d_top_2
    path tools, stageAs: 'tools/*'
  output:
    path 'datamap', emit: datamap
    path '*.log'
  script:
  """
  mkdir -p datamap
  tools/datamap datamap/map_glob ${cat} ${d_top_2} \\
    ${c.layer_threshold} ${c.max_neighbours} ${c.window.join(' ')} > datamap.log 2>&1 \\
    || { tail -n 40 datamap.log >&2; exit 1; }
  """
}

process mf6_input {
  tag "${run}"
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    path datamap
    path fields, stageAs: 'fields'
    tuple val(run), val(phase)
    path ggm
    path mod
    val args
    path mf6ggm
  output:
    path "${phase}", emit: tree
    path '*.log'
  script:
  """
  mkdir ${phase}
  ./${mf6ggm} ${ggm} ${args} > mf6ggm.${phase}.log 2>&1 \\
    || { tail -n 40 mf6ggm.${phase}.log >&2; exit 1; }
  """
}

process mf6 {
  tag "${phase}/${sol}"
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    path tree, stageAs: 'input'
    path strt
    val phase
    tuple val(sol), val(np), val(nam)
    val c
    path exe
  output:
    path "${phase}/models/run_output_bin/*", emit: bin
    path "${phase}/models/run_output_lst/*", emit: lst
    path "${phase}/solutions/run_output/*", emit: sim
    path '*.log'
  script:
  def launch = c.mode == 'par' ? "mpirun -np ${np} ${c.mpirun_args}" : ''
  def log = "mf6.${phase}.${sol}.log"
  """
  cp -RLl input ${phase}
  { (cd ${phase}/solutions/run_output && ${launch} ../../../${exe} -s ../run_input/${nam}) > ${log} 2>&1 \\
    && grep -q 'Normal termination' ${log}; } || { tail -n 40 ${log} >&2; exit 1; }
  """
}

process mf6_tree {
  tag "${phase}"
  publishDir "${params.output}/mf6ggm", mode: 'link'
  input:
    path tree, stageAs: 'input'
    path bin, stageAs: 'bin/*'
    path lst, stageAs: 'lst/*'
    path sim, stageAs: 'sim/*'
    val phase
  output:
    path "${phase}"
  script:
  """
  cp -RLl input ${phase}
  cp -RLl bin/. ${phase}/models/run_output_bin/
  cp -RLl lst/. ${phase}/models/run_output_lst/
  cp -RLl sim/. ${phase}/solutions/run_output/
  """
}

process post {
  tag "${run}/${job}"
  publishDir "${params.output}/post", mode: 'link', pattern: '*.nc',
    saveAs: { phase == 'steady-state' ? "${phase}/${it.replaceFirst(/\.\d{8}_l/, '_l')}" : "${phase}/${it}" }
  publishDir params.logs, mode: 'link', pattern: '*.log'
  input:
    path tree
    path fields, stageAs: 'fields'
    tuple val(run), val(phase)
    tuple val(job), path(inp)
    path mf6ggmpost
  output:
    path '*.nc'
    path '*.log'
  script:
  """
  ./${mf6ggmpost} ${inp} > mf6ggmpost.${phase}.${job}.log 2>&1 \\
    || { tail -n 40 mf6ggmpost.${phase}.${job}.log >&2; exit 1; }
  """
}

def cfg(name) { file("${params.output}/config/${name}") }
def tool(c, name) { file("${c.binaries}/${name}") }

workflow phase {
  take:
    c
    ph
    datamap
    fl
    strt
  main:
    def run = c.sim[ph]
    def nam = ['steady-state': 'ic_sh0', 'spin-up': 'spu', 'transient': 'spin-up' in c.phases ? 'ic_spu' : 'ic_ss'][ph]
    mf6_input(datamap, fl, [run, ph], cfg("mf6ggm_${run}.inp"), cfg("mf6_mod_${run}.inp"), c.mf6ggm_args, tool(c, 'mf6ggm'))
    def tree = mf6_input.out.tree
    def sols = tree.flatMap { files("${it}/solutions/run_input/s*.${c.mf6.mode}.mfsim.${nam}.nam") }
      .map { f ->
        def dd = f.readLines()*.trim().find { it.startsWith('DOMAIN_DECOMPOSITION') }
        [f.name.tokenize('.')[0], dd ? dd.tokenize()[1] as int : 1, f.name]
      }
    mf6(tree, strt, ph, sols, c.mf6, tool(c, c.mf6.mode == 'par' ? 'mf6_par' : 'mf6'))
    mf6_tree(tree, mf6.out.bin.collect(), mf6.out.lst.collect(), mf6.out.sim.collect(), ph)
    if (ph in c.post_phases)
      post(mf6_tree.out, fl, [run, ph], Channel.fromList(c.post_jobs.collect { [it, cfg("mf6ggmpost_${run}.${it}.inp")] }), tool(c, 'mf6ggmpost'))
  emit:
    mf6_tree.out
}
