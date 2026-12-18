<script setup lang="ts">
const props = defineProps<{ city: string, count: number }>()
defineEmits<{ close: [] }>()

// Each selection mounts its own request and job cursor. Never reuse another
// city's data, including while a slower response is still in flight.
const { data, status, refresh } = useFetch('/api/stats/city-detail', {
  query: { city: props.city },
  lazy: true,
})
const detail = computed(() => data.value && 'ranges' in data.value ? data.value : null)
const index = ref(0)
const job = computed(() => detail.value?.ranges?.[index.value])
const euro = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'EUR', minimumFractionDigits: 0 })
function range(low: number, high: number) {
  return low === high ? euro.format(low) : `${euro.format(low)}–${euro.format(high)}`
}
</script>

<template>
  <div aria-live="polite" class="tabular-nums">
    <div class="flex items-center justify-between gap-1">
      <h3 class="capitalize text-lg font-bold break-words min-w-0">{{ city }}</h3>
      <button aria-label="Close city details" @click="$emit('close')">×</button>
    </div>
    <p class="mb-4 text-ink-light">{{ count }} active {{ count === 1 ? 'job' : 'jobs' }}</p>
    <p v-if="status === 'pending' || status === 'idle'">Loading salaries…</p>
    <p v-else-if="status === 'error'">Could not load salaries. <button @click="refresh()">Retry</button></p>
    <template v-else-if="detail && job">
      <p class="label">Median range · EUR/year</p>
      <p class="font-bold text-[15px] my-1 text-[#146268]">{{ range(detail.medianLow, detail.medianHigh) }}</p>
      <p class="text-ink-light text-[11px]">Based on {{ detail.count }} of {{ count }} jobs</p>
      <dl class="my-4 space-y-2">
        <div><dt>Average</dt><dd>{{ range(detail.avgLow, detail.avgHigh) }}</dd></div>
        <div><dt>Lowest</dt><dd>{{ euro.format(detail.min) }}</dd></div>
        <div><dt>Highest</dt><dd>{{ euro.format(detail.max) }}</dd></div>
      </dl>
      <p class="label mb-2">Salary ranges</p>
      <div class="space-y-0.5 max-h-24 overflow-y-auto" aria-hidden="true">
        <div v-for="(row, i) in detail.ranges" :key="i" class="h-1 relative bg-surface-ruled">
          <span class="absolute h-full min-w-0.5" :class="i === index ? 'bg-accent' : 'bg-[#77aaa8]'"
            :style="{ left: `calc(${100 * row.low / detail.max}% - 2px)`, width: `${100 * (row.high - row.low) / detail.max}%` }" />
        </div>
      </div>
      <div class="flex justify-between text-[10px] text-ink-light mt-1"><span>€0</span>{{ euro.format(detail.max) }}</div>
      <div class="flex items-center gap-1 border-t border-ink-ghost mt-4 pt-3 mb-2">
        <p class="label mr-auto">Job {{ index + 1 }} / {{ detail.count }}</p>
        <button aria-label="Previous job" :disabled="!index" @click="index--">‹</button>
        <button aria-label="Next job" :disabled="index + 1 >= detail.count" @click="index++">›</button>
      </div>
      <a v-if="job.url" :href="job.url" target="_blank" rel="noopener" class="font-bold underline hover:text-accent">{{ job.title }}</a>
      <strong v-else>{{ job.title }}</strong>
      <p class="text-ink-light my-1">{{ job.company }}</p>
      <p class="font-bold">{{ range(job.low, job.high) }}</p>
      <p v-if="job.category && job.category !== 'Other'" class="label mt-1">{{ job.category }}</p>
    </template>
    <p v-else>No qualifying annual salary data for this city.</p>
  </div>
</template>

<style scoped>
.label { font-size: 10px; text-transform: uppercase; letter-spacing: .1em; color: var(--color-ink-light); }
dl div { display: flex; justify-content: space-between; gap: 4px; flex-wrap: wrap; font-size: 11px; }
dt { color: var(--color-ink-light); }
button { min-width: 30px; min-height: 30px; border: 1px solid var(--color-ink-ghost); cursor: pointer; }
button[aria-label] { font-size: 18px; }
button:disabled { opacity: .35; cursor: default; }
button:hover:not(:disabled) { color: var(--color-accent); }
</style>
