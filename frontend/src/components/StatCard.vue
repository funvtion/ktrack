<script setup lang="ts">
withDefaults(
  defineProps<{
    label: string
    value: string | number
    unit?: string
    hint?: string
    tone?: 'primary' | 'success' | 'warning' | 'danger' | 'info'
  }>(),
  { unit: '', hint: '', tone: 'primary' },
)
</script>

<template>
  <div class="stat-card kt-card" :class="`stat-card--${tone}`">
    <div class="stat-card__label">{{ label }}</div>
    <div class="stat-card__value">
      {{ value }}<span v-if="unit" class="stat-card__unit">{{ unit }}</span>
    </div>
    <div v-if="hint" class="stat-card__hint">{{ hint }}</div>
  </div>
</template>

<style scoped>
.stat-card {
  padding: 16px 18px;
  position: relative;
  overflow: hidden;
}

.stat-card::after {
  content: '';
  position: absolute;
  inset: 0 auto 0 0;
  width: 3px;
  background: var(--tone);
}

.stat-card--primary {
  --tone: var(--kt-primary);
}
.stat-card--success {
  --tone: var(--kt-success);
}
.stat-card--warning {
  --tone: var(--kt-warning);
}
.stat-card--danger {
  --tone: var(--kt-danger);
}
.stat-card--info {
  --tone: #8b95a8;
}

.stat-card__label {
  font-size: 12.5px;
  color: var(--kt-text-muted);
}

.stat-card__value {
  margin-top: 8px;
  font-size: 25px;
  font-weight: 650;
  line-height: 1.15;
  color: var(--kt-text);
  font-variant-numeric: tabular-nums;
}

.stat-card__unit {
  margin-left: 4px;
  font-size: 13px;
  font-weight: 500;
  color: var(--kt-text-muted);
}

.stat-card__hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--kt-text-muted);
}
</style>
