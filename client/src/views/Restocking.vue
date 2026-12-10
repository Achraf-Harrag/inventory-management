<script setup>
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrency as formatCurrencyUtil, formatCurrencyWithDecimals } from '../utils/currency'

const { t, currentCurrency } = useI18n()

const formatCurrency = (value) => formatCurrencyUtil(value, currentCurrency.value)
const formatUnitCost = (value) => formatCurrencyWithDecimals(value, currentCurrency.value, 2)

const budget = ref(10000)
const items = ref([])
const loading = ref(true)
const error = ref(null)
const placing = ref(false)
const orderError = ref(null)
const successMessage = ref(null)

// Per-SKU UI state: selection flag and editable quantity
const selected = ref({})
const quantities = ref({})

// Normalise a quantity input to an integer >= 1
const sanitizeQuantity = (value) => {
  const n = Math.floor(Number(value))
  return Number.isFinite(n) && n >= 1 ? n : 1
}

const setQuantity = (sku, value) => {
  quantities.value[sku] = sanitizeQuantity(value)
}

const getQuantity = (sku) => quantities.value[sku] ?? 1

const getLineTotal = (item) => getQuantity(item.sku) * item.unit_cost

const selectedItems = computed(() => items.value.filter(item => selected.value[item.sku]))

const selectedTotal = computed(() =>
  selectedItems.value.reduce((sum, item) => sum + getLineTotal(item), 0)
)

const remaining = computed(() => budget.value - selectedTotal.value)
const overBudget = computed(() => selectedTotal.value > budget.value)
const canPlaceOrder = computed(() =>
  !placing.value && selectedItems.value.length > 0 && !overBudget.value
)

// Guards against out-of-order responses when the slider moves quickly
let requestId = 0

const loadRecommendations = async () => {
  const currentRequest = ++requestId
  try {
    error.value = null
    const data = await api.getRestockRecommendations(budget.value)
    if (currentRequest !== requestId) return

    items.value = data.items
    // Recommended items start selected at their recommended quantity
    selected.value = Object.fromEntries(data.items.map(i => [i.sku, true]))
    quantities.value = Object.fromEntries(data.items.map(i => [i.sku, sanitizeQuantity(i.recommended_quantity)]))
  } catch (err) {
    if (currentRequest !== requestId) return
    error.value = t('restocking.loadFailed') + err.message
  } finally {
    if (currentRequest === requestId) loading.value = false
  }
}

// Debounce slider changes so we don't fetch on every step
let debounceTimer = null
watch(budget, () => {
  successMessage.value = null
  orderError.value = null
  clearTimeout(debounceTimer)
  debounceTimer = setTimeout(loadRecommendations, 300)
})

const placeOrder = async () => {
  if (!canPlaceOrder.value) return
  placing.value = true
  orderError.value = null
  successMessage.value = null
  try {
    const order = await api.createRestockOrder({
      items: selectedItems.value.map(item => ({ sku: item.sku, quantity: getQuantity(item.sku) }))
    })
    successMessage.value = t('restocking.orderSuccess', {
      orderNumber: order.order_number,
      days: order.lead_time_days
    })
    await loadRecommendations()
  } catch (err) {
    orderError.value = t('restocking.orderFailed') + err.message
  } finally {
    placing.value = false
  }
}

onMounted(loadRecommendations)
onBeforeUnmount(() => clearTimeout(debounceTimer))
</script>

<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div class="card budget-card">
      <label class="budget-label" for="budget-slider">{{ t('restocking.budgetLabel') }}</label>
      <div class="budget-control">
        <input
          id="budget-slider"
          v-model.number="budget"
          type="range"
          min="0"
          max="50000"
          step="500"
          class="budget-slider"
        />
        <span class="budget-readout">{{ formatCurrency(budget) }}</span>
      </div>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="stats-grid">
        <div class="stat-card info">
          <div class="stat-label">{{ t('restocking.budget') }}</div>
          <div class="stat-value">{{ formatCurrency(budget) }}</div>
        </div>
        <div :class="['stat-card', overBudget ? 'danger' : 'success']">
          <div class="stat-label">{{ t('restocking.selectedTotal') }}</div>
          <div class="stat-value">{{ formatCurrency(selectedTotal) }}</div>
        </div>
        <div :class="['stat-card', remaining < 0 ? 'danger' : 'warning']">
          <div class="stat-label">{{ t('restocking.remaining') }}</div>
          <div class="stat-value">{{ formatCurrency(remaining) }}</div>
        </div>
      </div>

      <div v-if="overBudget" class="alert alert-warning" role="alert">{{ t('restocking.overBudget') }}</div>
      <div v-if="successMessage" class="alert alert-success" role="status">{{ successMessage }}</div>
      <div v-if="orderError" class="alert alert-error" role="alert">{{ orderError }}</div>

      <div class="card">
        <div class="card-header header-row">
          <h3 class="card-title">{{ t('restocking.recommendations') }} ({{ items.length }})</h3>
          <button class="place-order-btn" :disabled="!canPlaceOrder" @click="placeOrder">
            {{ placing ? t('restocking.placing') : t('restocking.placeOrder') }}
          </button>
        </div>

        <div v-if="items.length === 0" class="empty-state">{{ t('restocking.empty') }}</div>
        <div v-else class="table-container">
          <table>
            <thead>
              <tr>
                <th class="col-check">{{ t('restocking.table.select') }}</th>
                <th>{{ t('restocking.table.sku') }}</th>
                <th>{{ t('restocking.table.name') }}</th>
                <th>{{ t('restocking.table.category') }}</th>
                <th>{{ t('restocking.table.shortfall') }}</th>
                <th>{{ t('restocking.table.unitCost') }}</th>
                <th>{{ t('restocking.table.quantity') }}</th>
                <th>{{ t('restocking.table.lineTotal') }}</th>
                <th>{{ t('restocking.table.leadTime') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in items" :key="item.sku" :class="{ 'row-unselected': !selected[item.sku] }">
                <td class="col-check">
                  <input
                    v-model="selected[item.sku]"
                    type="checkbox"
                    :aria-label="`${t('restocking.table.select')} ${item.sku}`"
                  />
                </td>
                <td><strong>{{ item.sku }}</strong></td>
                <td>{{ item.name }}</td>
                <td>{{ item.category }}</td>
                <td>{{ item.shortfall }}</td>
                <td>{{ formatUnitCost(item.unit_cost) }}</td>
                <td>
                  <input
                    :value="getQuantity(item.sku)"
                    type="number"
                    min="1"
                    step="1"
                    class="qty-input"
                    :aria-label="`${t('restocking.table.quantity')} ${item.sku}`"
                    @input="setQuantity(item.sku, $event.target.value)"
                    @change="$event.target.value = getQuantity(item.sku)"
                  />
                </td>
                <td><strong>{{ formatCurrency(getLineTotal(item)) }}</strong></td>
                <td>{{ item.lead_time_days }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.budget-card {
  padding: 1.25rem 1.5rem;
  margin-bottom: 1.5rem;
}

.budget-label {
  display: block;
  font-size: 0.875rem;
  font-weight: 600;
  color: #64748b;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  margin-bottom: 0.75rem;
}

.budget-control {
  display: flex;
  align-items: center;
  gap: 1.5rem;
}

.budget-slider {
  flex: 1;
  accent-color: #0f172a;
}

.budget-readout {
  min-width: 110px;
  text-align: right;
  font-size: 1.5rem;
  font-weight: 700;
  color: #0f172a;
}

.header-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.place-order-btn {
  padding: 0.5rem 1.25rem;
  background: #0f172a;
  color: white;
  border: none;
  border-radius: 6px;
  font-size: 0.875rem;
  font-weight: 600;
  cursor: pointer;
  transition: background 0.2s;
}

.place-order-btn:hover:not(:disabled) {
  background: #1e293b;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.alert {
  padding: 0.75rem 1rem;
  border-radius: 8px;
  margin-bottom: 1rem;
  font-size: 0.875rem;
  border: 1px solid;
}

.alert-warning {
  background: #fefce8;
  border-color: #fde68a;
  color: #92400e;
}

.alert-success {
  background: #f0fdf4;
  border-color: #bbf7d0;
  color: #166534;
}

.alert-error {
  background: #fef2f2;
  border-color: #fecaca;
  color: #991b1b;
}

.empty-state {
  padding: 2rem;
  text-align: center;
  color: #64748b;
}

.col-check {
  width: 70px;
  text-align: center;
}

.qty-input {
  width: 80px;
  padding: 0.25rem 0.5rem;
  border: 1px solid #e2e8f0;
  border-radius: 6px;
  color: #0f172a;
}

.row-unselected {
  opacity: 0.55;
}
</style>
