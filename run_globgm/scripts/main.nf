include { preprocess_inputs; map_glob; phase as ss; phase as spu; phase as tr } from './stages'

def src(name) { file("${projectDir.parent.parent}/src/python/${name}") }

def generate_configs() {
  def p = ['python', src('globgm_config.py'), params.config, params.output].execute()
  p.waitForProcessOutput(System.out, System.err)
  if (p.exitValue() != 0) error('globgm_config.py failed')
  new groovy.json.JsonSlurper().parse(file("${params.output}/config/params.json"))
}

workflow {
  def c = generate_configs()

  preprocess_inputs([fields: c.fields, subbasins: c.subbasins],
    files("${projectDir.parent.parent}/src/python/{globgm_raster,make_subbasins,make_d_top_2,make_fields}.py"))

  map_glob(c.map_glob + [window: c.fields.window], preprocess_inputs.out.subbasins, preprocess_inputs.out.d_top_2, [file("${c.binaries}/datamap")])

  def prev = ss(c, 'steady-state', map_glob.out.datamap, preprocess_inputs.out.fields, [])
  if ('spin-up' in c.phases) prev = spu(c, 'spin-up', map_glob.out.datamap, preprocess_inputs.out.fields, prev)
  if ('transient' in c.phases) tr(c, 'transient', map_glob.out.datamap, preprocess_inputs.out.fields, prev)
}

workflow.onComplete {
  if (!workflow.profile.tokenize(',').contains('slurm')) return
  def p = ['python', src('job_stats.py'), params.logs].execute()
  p.waitForProcessOutput(System.out, System.err)
  if (p.exitValue() != 0) log.warn('job_stats.py failed')
}
  // return   // hack: stop after preprocess_inputs; delete to run the rest
