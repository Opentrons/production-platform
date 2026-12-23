<template>
  <main class="test-versions-page">
    <header class="test-versions-header">
      <div class="test-versions-brand">
        <a href="/" aria-label="Productions"><span class="test-versions-mark">V</span></a>
        <div>
          <span class="test-versions-kicker">PRODUCTIONS</span>
          <h1>{{ t('versions.testVersions.title') }}</h1>
        </div>
      </div>
      <div class="test-versions-actions">
        <a class="test-versions-home" href="/">{{ t('versions.testVersions.backHome') }}</a>
        <el-button text class="test-versions-refresh" :icon="Refresh" :loading="activeTab === 'duro' ? duroLoading : testLoading" @click="refreshActive">
          {{ t('common.actions.refresh') }}
        </el-button>
        <AuthUserMenu variant="dark" />
      </div>
    </header>

    <section class="test-versions-content">
      <div class="test-versions-intro">
        <div>
          <p class="eyebrow">{{ t('versions.testVersions.eyebrow') }}</p>
          <h2>{{ t('versions.testVersions.heading') }}</h2>
          <p>{{ t('versions.testVersions.subtitle') }}</p>
        </div>
        <div class="test-versions-source" :class="{ 'is-ready': sourceReady }">
          <span class="source-dot"></span>
          {{ activeSourceLabel }}
        </div>
      </div>

      <nav class="test-versions-tabs" role="tablist" :aria-label="t('versions.testVersions.tabNavigation')">
        <button
          class="test-versions-tab"
          :class="{ 'is-active': activeTab === 'duro' }"
          type="button"
          role="tab"
          :aria-selected="activeTab === 'duro'"
          @click="selectTab('duro')"
        >
          <Connection :size="18" aria-hidden="true" />
          <span>Duro Version</span>
          <strong v-if="duroCatalog">{{ duroCatalog.child_component_count }}</strong>
        </button>
        <button
          class="test-versions-tab"
          :class="{ 'is-active': activeTab === 'test' }"
          type="button"
          role="tab"
          :aria-selected="activeTab === 'test'"
          @click="selectTab('test')"
        >
          <Tickets :size="18" aria-hidden="true" />
          <span>Test Version</span>
          <strong v-if="testRecords.length">{{ testRecords.length }}</strong>
        </button>
        <button
          class="test-versions-tab"
          :class="{ 'is-active': activeTab === 'settings' }"
          type="button"
          role="tab"
          :aria-selected="activeTab === 'settings'"
          @click="selectTab('settings')"
        >
          <Setting :size="18" aria-hidden="true" />
          <span>Compare Setting</span>
          <strong v-if="comparisonRules.length">{{ comparisonRules.length }}</strong>
        </button>
      </nav>

      <section v-if="activeTab === 'duro'" class="test-versions-panel" role="tabpanel">
        <div v-if="duroCatalog" class="test-versions-summary">
          <div><span>{{ t('versions.testVersions.productsScanned') }}</span><strong>{{ duroCatalog.products_scanned }}</strong></div>
          <div><span>{{ t('versions.testVersions.matchedProducts') }}</span><strong>{{ duroCatalog.matched_products }}</strong></div>
          <div><span>{{ t('versions.testVersions.parentMenus') }}</span><strong>{{ duroCatalog.parent_menu_count }}</strong></div>
          <div><span>{{ t('versions.testVersions.childComponents') }}</span><strong>{{ duroCatalog.child_component_count }}</strong></div>
        </div>

        <div class="test-versions-toolbar">
          <div>
            <p class="panel-kicker">DURO CATALOG</p>
            <h3>{{ t('versions.testVersions.duroTitle') }}</h3>
          </div>
          <el-input v-model="duroSearch" :prefix-icon="Search" clearable :placeholder="t('versions.testVersions.searchPlaceholder')" />
        </div>

        <div v-if="duroLoading && !duroCatalog" class="test-versions-state">
          <el-icon class="is-loading"><Loading /></el-icon>
          <span>{{ t('versions.testVersions.loadingDuro') }}</span>
        </div>
        <el-result v-else-if="duroError && !duroCatalog" icon="warning" :title="t('versions.testVersions.loadFailed')" :sub-title="duroError">
          <template #extra><el-button type="primary" @click="loadDuro(true)">{{ t('common.actions.retry') }}</el-button></template>
        </el-result>
        <div v-else-if="!filteredGroups.length" class="test-versions-state is-empty">
          <Connection :size="34" aria-hidden="true" />
          <strong>{{ duroCatalog ? t('versions.testVersions.noMatches') : t('versions.testVersions.noDuroData') }}</strong>
          <span v-if="duroCatalog">{{ t('versions.testVersions.noMatchesHint') }}</span>
        </div>
        <div v-else class="test-version-table-shell">
          <div class="test-version-tree-head-shell">
            <div class="test-version-tree-head">
              <span>{{ t('versions.testVersions.treeComponent') }}</span>
              <span>{{ t('versions.testVersions.treeKind') }}</span>
              <span>{{ t('versions.testVersions.appVersion') }}</span>
              <span>{{ t('versions.testVersions.firmwareVersion') }}</span>
              <span>{{ t('versions.testVersions.commitHash') }}</span>
              <span>{{ t('versions.testVersions.commitHashId') }}</span>
              <span>{{ t('versions.testVersions.revision') }}</span>
              <span>{{ t('versions.testVersions.description') }}</span>
              <span>{{ t('common.actions.edit') }}</span>
            </div>
          </div>
          <div class="test-version-tree-shell">
            <el-tree
              class="test-version-tree"
              :data="versionTreeData"
              node-key="key"
              :props="treeProps"
              :default-expanded-keys="expandedTreeKeys"
              :auto-expand-parent="false"
              @node-expand="setTreeExpanded($event, true)"
              @node-collapse="setTreeExpanded($event, false)"
              :default-expand-all="false"
              :expand-on-click-node="false"
              :empty-text="t('versions.testVersions.noMatches')"
            >
              <template #default="{ data }">
                <div class="test-version-tree-node" :class="[`is-${data.nodeType}`, { 'is-excluded': data.comparison_enabled === false }]">
                  <div class="tree-node-main">
                    <el-checkbox
                      v-if="data.nodeType === 'component'"
                      :model-value="data.comparison_enabled !== false"
                      :disabled="savingDuroKeys.has(duroSettingsKey(data))"
                      :aria-label="t('versions.testVersions.includeComparison', { name: data.name })"
                      @click.stop
                      @change="(value: string | number | boolean) => toggleDuroComparison(data, Boolean(value))"
                    />
                    <span class="tree-node-icon">
                      <Box v-if="data.nodeType === 'product'" :size="15" aria-hidden="true" />
                      <FolderOpened v-else-if="data.nodeType === 'parent'" :size="15" aria-hidden="true" />
                      <Box v-else :size="14" aria-hidden="true" />
                    </span>
                    <div>
                      <strong :title="data.cpn || data.id">{{ data.cpn || data.id }}</strong>
                      <span :title="data.name || t('versions.testVersions.unnamedComponent')">{{ data.name || t('versions.testVersions.unnamedComponent') }}</span>
                      <el-tooltip v-if="data.updated" placement="top">
                        <template #content>
                          <div>{{ t('versions.testVersions.originalDuro') }}</div>
                          <div>App: {{ data.original_versions?.app_version || '—' }}</div>
                          <div>FW: {{ data.original_versions?.firmware_version || '—' }}</div>
                          <div>CommitHash ID: {{ data.original_versions?.test_commit_id || '—' }}</div>
                        </template>
                        <el-tag size="small" type="warning" class="duro-updated-tag">Updated</el-tag>
                      </el-tooltip>
                    </div>
                  </div>
                  <span class="tree-node-kind" :title="data.category || data.nodeTypeLabel || '—'">{{ data.category || data.nodeTypeLabel || '—' }}</span>
                  <span :title="displayVersion(data.app_version)" :class="{ 'version-value': data.app_version }">{{ displayVersion(data.app_version) }}</span>
                  <span :title="displayVersion(data.firmware_version)" :class="{ 'version-value': data.firmware_version }">{{ displayVersion(data.firmware_version) }}</span>
                  <div class="tree-node-commit">
                    <code v-if="data.test_commit_hash" :title="data.test_commit_hash">{{ data.test_commit_hash }}</code>
                    <span v-else title="—">—</span>
                    <small v-if="shouldShowTestTag(data)" :title="data.test_tag || ''">{{ data.test_tag }}</small>
                  </div>
                  <div class="tree-node-commit">
                    <a
                      v-if="data.test_commit_id"
                      class="commit-id-link"
                      :href="`https://github.com/Opentrons/opentrons/commit/${data.test_commit_id}`"
                      target="_blank"
                      rel="noopener noreferrer"
                      :title="data.test_commit_id"
                    >{{ shortCommitId(data.test_commit_id) }}</a>
                    <span v-else title="—">—</span>
                  </div>
                  <span :title="data.revision || '—'">{{ data.revision || '—' }}</span>
                  <span class="description-cell" :title="data.description || data.source_text">{{ descriptionPreview(data.description || data.source_text) }}</span>
                  <el-button v-if="data.nodeType === 'component'" link type="primary" :icon="Edit" @click.stop="openDuroEditor(data)">
                    {{ t('common.actions.edit') }}
                  </el-button>
                  <span v-else></span>
                </div>
              </template>
            </el-tree>
          </div>
        </div>
        <el-alert v-if="duroError && duroCatalog" class="test-versions-inline-error" type="warning" :closable="false">{{ duroError }}</el-alert>
        <footer v-if="duroCatalog" class="test-versions-footer">
          <span>{{ t('versions.testVersions.updatedAt', { time: formatDate(duroCatalog.fetched_at) }) }}</span>
          <span>{{ duroCatalog.cached ? t('versions.common.sqliteCache') : t('versions.testVersions.duroSource') }}</span>
        </footer>
      </section>

      <section v-else-if="activeTab === 'test'" class="test-versions-panel" role="tabpanel">
        <div v-if="testRecords.length || (!testLoading && !testError)" class="version-dashboard"
          role="group" :aria-label="t('versions.testVersions.dashboard.title')">
          <div class="version-metric">
            <div class="metric-title"><el-icon><Box /></el-icon>{{ t('versions.testVersions.dashboard.products') }}</div>
            <strong>{{ dashboard.total }}</strong>
            <span>{{ t('versions.testVersions.dashboard.types', { count: dashboard.types }) }}</span>
          </div>
          <div class="version-metric is-rate">
            <div class="metric-title"><el-icon><CircleCheck /></el-icon>{{ t('versions.testVersions.dashboard.rate') }}</div>
            <strong>{{ dashboard.rate }}</strong>
            <span>{{ t('versions.testVersions.dashboard.results', { pass: dashboard.pass, fail: dashboard.fail }) }}</span>
            <div class="metric-track" aria-hidden="true"><div :style="{ width: dashboard.rate === '—' ? '0%' : dashboard.rate }"></div></div>
          </div>
          <div class="version-metric is-pending">
            <div class="metric-title"><el-icon><Clock /></el-icon>{{ t('versions.testVersions.dashboard.pending') }}</div>
            <strong>{{ dashboard.todo }}</strong>
            <span>{{ t('versions.testVersions.dashboard.excluded', { count: dashboard.excluded }) }}</span>
          </div>
          <div class="version-metric is-alerts">
            <div class="metric-title">
              <el-icon><Warning /></el-icon>{{ t('versions.testVersions.dashboard.alerts') }}
              <el-tooltip :content="t('versions.testVersions.dashboard.alertHint')" placement="top" :popper-style="{ maxWidth: '310px' }">
                <el-icon tabindex="0" :aria-label="t('versions.testVersions.dashboard.alertHint')"><QuestionFilled /></el-icon>
              </el-tooltip>
            </div>
            <strong>{{ dashboard.alerts }}</strong>
            <span>{{ t('versions.testVersions.dashboard.affected', { count: dashboard.affected }) }}</span>
          </div>
        </div>
        <div class="test-versions-toolbar">
          <div>
            <p class="panel-kicker">TEST CAPTURE</p>
            <h3>{{ t('versions.testVersions.testTitle') }}</h3>
          </div>
          <div class="test-versions-toolbar-actions">
            <el-input v-model="testSearch" :prefix-icon="Search" clearable :placeholder="t('versions.testVersions.testSearchPlaceholder')" />
            <el-button :icon="Download" :disabled="!filteredBarcodeRows.length" :title="t('versions.testVersions.exportHint')" @click="exportTestVersions">
              {{ t('versions.testVersions.exportCsv') }}
            </el-button>
            <el-button type="primary" :icon="Plus" @click="openAddVersionDialog">
              {{ t('versions.testVersions.addVersion') }}
            </el-button>
          </div>
        </div>
        <div v-if="testLoading && !testRecords.length" class="test-versions-state">
          <el-icon class="is-loading"><Loading /></el-icon>
          <span>{{ t('versions.testVersions.loadingTest') }}</span>
        </div>
        <el-result v-else-if="testError && !testRecords.length" icon="warning" :title="t('versions.testVersions.loadFailed')" :sub-title="testError">
          <template #extra><el-button type="primary" @click="loadTestVersions(true)">{{ t('common.actions.retry') }}</el-button></template>
        </el-result>
        <div v-else-if="!filteredBarcodeRows.length" class="test-versions-state is-empty">
          <el-icon :size="32" aria-hidden="true"><Tickets /></el-icon>
          <strong>{{ t('versions.testVersions.noTestData') }}</strong>
          <span>{{ t('versions.testVersions.noTestDataHint') }}</span>
          <el-button type="primary" :icon="Plus" @click="openAddVersionDialog">
            {{ t('versions.testVersions.addVersion') }}
          </el-button>
        </div>
        <div v-else class="test-version-table-wrap test-history-table-wrap">
          <table class="test-version-table test-barcode-table">
            <thead>
              <tr>
                <th>{{ t('versions.testVersions.product') }}</th>
                <th>{{ t('versions.testVersions.barcode') }}</th>
                <th>{{ t('versions.testVersions.testField') }}</th>
                <th>{{ t('versions.testVersions.testVersion') }}</th>
                <th>{{ t('versions.testVersions.apiVersion') }}</th>
                <th>{{ t('versions.testVersions.firmware') }}</th>
                <th>{{ t('versions.testVersions.compareStatus') }}</th>
                <th>{{ t('versions.testVersions.queriedAt') }}</th>
                <th>{{ t('versions.testVersions.lastQueriedBy') }}</th>
                <th>{{ t('versions.common.actions') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="row in filteredBarcodeRows"
                :key="row.id"
                class="clickable-table-row"
                @click="openComparisonDialog(row)"
              >
                <td :title="row.product_name">
                  <strong>{{ row.product_name }}</strong>
                </td>
                <td :title="row.barcode"><code>{{ row.barcode }}</code></td>
                <td @click.stop>
                  <el-select
                    :model-value="row.defaultTestKey"
                    size="small"
                    class="test-field-select"
                    @change="(value: string) => selectedTestKeyByRecord[row.id] = value"
                  >
                    <el-option
                      v-for="option in row.testOptions"
                      :key="option.key"
                      :label="option.label"
                      :value="option.key"
                    />
                  </el-select>
                </td>
                <td :title="row.activeTest.test_version || '—'"><span class="version-value">{{ displayTestVersion(row.activeTest) }}</span></td>
                <td :title="row.appVersion"><span :class="{ 'version-value': row.appVersion !== '—' }">{{ row.appVersion }}</span></td>
                <td :title="row.firmware">{{ row.firmware }}</td>
                <td>
                  <el-tag
                    size="small"
                    :type="statusTagType(row.compareStatus)"
                    class="compare-status-tag"
                  >
                    {{ row.compareStatus }}
                  </el-tag>
                </td>
                <td :title="formatDate(row.activeTest.queried_at)">{{ formatDate(row.activeTest.queried_at) }}</td>
                <td :title="row.queriedBy">{{ row.queriedBy }}</td>
                <td @click.stop>
                  <el-button
                    link
                    type="danger"
                    :icon="Delete"
                    :loading="deletingVersionRecordIds.has(row.id)"
                    @click="deleteVersionRecord(row)"
                  >
                    {{ t('common.actions.delete') }}
                  </el-button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <el-alert v-if="testError && testRecords.length" class="test-versions-inline-error" type="warning" :closable="false">{{ testError }}</el-alert>
      </section>

      <section v-else class="test-versions-panel" role="tabpanel">
        <div class="test-versions-toolbar">
          <div>
            <p class="panel-kicker">COMPARISON RULES</p>
          </div>
          <el-button type="primary" :icon="Plus" @click="openRuleDialog()">
            {{ t('versions.testVersions.addRule') }}
          </el-button>
        </div>

        <div class="comparison-settings">
          <table class="test-version-table comparison-rule-table">
            <thead>
              <tr>
                <th>{{ t('versions.testVersions.product') }}</th>
                <th>{{ t('versions.testVersions.selectProduct') }}</th>
                <th>{{ t('versions.testVersions.selectSoftwareFirmware') }}</th>
                <th>{{ t('versions.testVersions.ruleTests') }}</th>
                <th>{{ t('versions.testVersions.ruleFields') }}</th>
                <th class="comparison-rule-actions">{{ t('versions.common.actions') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-if="!comparisonRules.length">
                <td colspan="6">{{ t('versions.testVersions.noRules') }}</td>
              </tr>
              <tr v-for="rule in comparisonRules" :key="rule.id">
                <td :title="rule.productName">{{ rule.productName }}</td>
                <td :title="rule.duroProductLabel">{{ rule.duroProductLabel }}</td>
                <td :title="rule.duroParentLabel">{{ rule.duroParentLabel }}</td>
                <td>
                  <div v-for="(name, index) in rule.testNames" :key="index">{{ numberedTest(name, index, rule.componentIds?.[index]) }}</div>
                </td>
                <td :title="rule.fields.map(fieldLabel).join(' · ')">{{ rule.fields.map(fieldLabel).join(' · ') }}</td>
                <td>
                  <el-button link type="primary" @click="openRuleDialog(rule)">{{ t('common.actions.edit') }}</el-button>
                  <el-button link type="primary" :loading="copyingRules.has(rule.id)" @click="copyComparisonRule(rule)">
                    {{ t('versions.testVersions.copyRule') }}
                  </el-button>
                  <el-button link type="danger" @click="deleteComparisonRule(rule.id)">{{ t('common.actions.delete') }}</el-button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </section>

    <el-dialog
      v-model="addDialogVisible"
      :title="t('versions.testVersions.addVersion')"
      width="min(640px, calc(100vw - 32px))"
      :show-close="!addCaptureLoading"
      :close-on-click-modal="!addCaptureLoading"
      :close-on-press-escape="!addCaptureLoading"
      class="test-version-add-dialog"
      destroy-on-close
      @closed="resetAddDialog"
    >
      <el-form class="add-version-form" :disabled="addCaptureLoading" @submit.prevent>
        <el-alert v-if="duroError && !duroCatalog" type="error" :closable="false" :title="duroError">
          <el-button link :loading="duroLoading" @click="loadDuro()">{{ t('common.actions.retry') }}</el-button>
        </el-alert>
        <label class="add-version-field">
          <span>{{ t('versions.testVersions.selectProduct') }}</span>
          <el-select
            v-model="addForm.productId"
            filterable
            :loading="duroLoading && !duroCatalog"
            :placeholder="t('versions.testVersions.selectProductPlaceholder')"
            @change="onAddProductChange"
          >
            <el-option
              v-for="product in duroProductOptions"
              :key="product.id"
              :label="product.label"
              :value="product.id"
            />
          </el-select>
        </label>

        <label class="add-version-field">
          <span>{{ t('versions.testVersions.selectSoftwareFirmware') }}</span>
          <el-select
            v-model="addForm.parentId"
            filterable
            :disabled="!addForm.productId"
            :placeholder="t('versions.testVersions.selectSoftwareFirmwarePlaceholder')"
            @change="onAddParentChange"
          >
            <el-option
              v-for="group in selectedProductGroups"
              :key="group.parent_id"
              :label="softwareFirmwareLabel(group)"
              :value="group.parent_id"
            />
          </el-select>
        </label>

        <label class="add-version-field">
          <span>{{ t('versions.testVersions.testField') }}</span>
          <el-select
            v-model="addForm.componentId"
            filterable
            :loading="versionProductsLoading || comparisonRulesLoading"
            :disabled="!captureTestOptions.length"
            :placeholder="t('versions.testVersions.selectTestPlaceholder')"
          >
            <el-option
              v-for="child in captureTestOptions"
              :key="child.id"
              :label="child.label"
              :value="child.id"
            />
          </el-select>
          <small v-if="selectedCaptureProduct && !comparisonRulesLoading && !captureTestOptions.length">
            {{ t('versions.testVersions.noConfiguredTests') }}
          </small>
        </label>

        <div class="add-version-field">
          <el-radio-group v-model="addForm.manual" size="small" :aria-label="t('versions.testVersions.selectDevice')">
            <el-radio-button :value="false">{{ t('versions.testVersions.onlineDevice') }}</el-radio-button>
            <el-radio-button :value="true">{{ t('versions.testVersions.manualDevice') }}</el-radio-button>
          </el-radio-group>
          <el-input v-if="addForm.manual" v-model="addForm.manualIp" placeholder="192.168.6.55" clearable />
          <div v-else class="add-version-device-row">
            <el-select
              v-model="addForm.deviceIp"
              filterable
              class="add-version-device-select"
              :loading="deviceListLoading"
              :placeholder="t('versions.testVersions.selectDevicePlaceholder')"
            >
              <el-option
                v-for="robot in onlineDevices"
                :key="robot.ip"
                :label="deviceLabel(robot)"
                :value="robot.ip"
              />
            </el-select>
            <el-button :icon="Refresh" :loading="deviceListRefreshing" @click="refreshDeviceList">
              {{ t('versions.testVersions.refreshDevices') }}
            </el-button>
          </div>
          <small v-if="addForm.manual && addForm.manualIp && !validDeviceIp(addForm.manualIp)" role="alert">{{ t('versions.testVersions.manualIpHint') }}</small>
          <small v-if="!addForm.manual && !onlineDevices.length && !deviceListLoading">{{ t('versions.testVersions.noDevices') }}</small>
        </div>

        <label class="add-version-field">
          <span>{{ t('versions.testVersions.queriedBy') }}</span>
          <el-input v-model="addForm.queriedBy" maxlength="120" :placeholder="t('versions.testVersions.queriedByPlaceholder')" />
        </label>

        <div v-if="selectedSoftwareFirmwareGroup" class="add-version-reference">
          <p>{{ t('versions.testVersions.duroReference') }}</p>
          <small v-if="!referenceChildren.length">{{ t('versions.testVersions.noComparisonRows') }}</small>
          <ul v-else>
            <li v-for="child in referenceChildren" :key="child.id">
              <strong>{{ selectedTest?.label }}</strong>
              <span>
                App {{ displayVersion(child.app_version) }}
                · FW {{ displayVersion(child.firmware_version) }}
                <span v-if="child.test_commit_id" :title="child.test_commit_id"> · {{ shortCommitId(child.test_commit_id) }}</span>
              </span>
            </li>
          </ul>
        </div>

        <el-alert
          v-if="addDialogError"
          type="error"
          :closable="false"
          :title="addDialogError"
          class="add-version-alert"
        />

      </el-form>

      <template #footer>
        <el-button :disabled="addCaptureLoading" @click="addDialogVisible = false">{{ t('common.actions.close') }}</el-button>
        <el-button
          type="primary"
          :loading="addCaptureLoading"
          :disabled="!canCaptureVersion"
          @click="captureAddVersion"
        >
          {{ t('versions.testVersions.readVersion') }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="ruleDialogVisible"
      :title="editingRuleId ? t('common.actions.edit') : t('versions.testVersions.addRule')"
      width="min(760px, calc(100vw - 32px))"
      class="comparison-rule-dialog"
      destroy-on-close
      @closed="resetRuleForm"
    >
      <div class="comparison-rule-form">
        <label class="add-version-field">
          <span>{{ t('versions.testVersions.ruleProduct') }}</span>
          <el-select v-model="ruleForm.productType" :placeholder="t('versions.testVersions.selectCaptureProductPlaceholder')" @change="resetRuleTests">
            <el-option
              v-for="product in versionProducts"
              :key="product.key"
              :label="formatVersionProductName(product.key, product.label)"
              :value="product.key"
            />
          </el-select>
        </label>
        <label class="add-version-field">
          <span>{{ t('versions.testVersions.selectProduct') }}</span>
          <el-select v-model="ruleForm.duroProductId" filterable :placeholder="t('versions.testVersions.selectProductPlaceholder')" @change="onRuleDuroProductChange">
            <el-option
              v-for="product in duroProductOptions"
              :key="product.id"
              :label="product.label"
              :value="product.id"
            />
          </el-select>
        </label>
        <label class="add-version-field">
          <span>{{ t('versions.testVersions.selectSoftwareFirmware') }}</span>
          <el-select v-model="ruleForm.duroParentId" filterable :disabled="!ruleForm.duroProductId" :placeholder="t('versions.testVersions.selectSoftwareFirmwarePlaceholder')" @change="resetRuleTests">
            <el-option
              v-for="group in ruleDuroGroups"
              :key="group.parent_id"
              :label="softwareFirmwareLabel(group)"
              :value="group.parent_id"
            />
          </el-select>
        </label>
        <div class="add-version-field">
          <span>{{ t('versions.testVersions.ruleTests') }}</span>
          <el-select v-model="ruleForm.componentIds" multiple filterable :multiple-limit="50" :disabled="!selectedRuleDuroGroup" :placeholder="t('versions.testVersions.selectTestPlaceholder')">
            <el-option
              v-for="child in ruleTestOptions"
              :key="child.id"
              :label="numberedTest(componentName(child), ruleForm.componentIds.indexOf(child.id), child.id)"
              :value="child.id"
            />
          </el-select>
          <div class="add-version-device-row">
            <el-input
              v-model="ruleForm.manualTest"
              maxlength="200"
              clearable
              :disabled="!selectedRuleDuroGroup"
              :placeholder="t('versions.testVersions.manualTestPlaceholder')"
              @keydown.enter.prevent="addManualTest"
            />
            <el-button :icon="Plus" :disabled="!canAddManualTest" @click="addManualTest">
              {{ t('versions.testVersions.addManualTest') }}
            </el-button>
          </div>
          <small v-if="ruleForm.manualTest.trim() && !canAddManualTest">{{ t('versions.testVersions.manualTestInvalid') }}</small>
        </div>
        <label class="add-version-field">
          <span>{{ t('versions.testVersions.ruleFields') }}</span>
          <el-checkbox-group v-model="ruleForm.fields">
            <el-checkbox label="test_version">{{ t('versions.testVersions.testVersion') }}</el-checkbox>
            <el-checkbox label="app_version">{{ t('versions.testVersions.apiVersion') }}</el-checkbox>
            <el-checkbox label="firmware">{{ t('versions.testVersions.firmware') }}</el-checkbox>
          </el-checkbox-group>
        </label>
      </div>
      <template #footer>
        <el-button @click="ruleDialogVisible = false">{{ t('common.actions.cancel') }}</el-button>
        <el-button type="primary" :icon="Plus" :disabled="!canSaveRule" @click="saveComparisonRule">
          {{ editingRuleId ? t('common.actions.save') : t('versions.testVersions.addRule') }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="duroEditVisible" :title="t('versions.testVersions.editDuroVersion')" width="min(560px, calc(100vw - 32px))" :close-on-click-modal="!duroEditSaving" :show-close="!duroEditSaving" :close-on-press-escape="!duroEditSaving">
      <div class="add-version-form">
        <strong>{{ editingDuroNode?.name }}</strong>
        <p class="duro-edit-hint">{{ t('versions.testVersions.editDuroHint') }}</p>
        <label class="add-version-field">
          <span>{{ t('versions.testVersions.appVersion') }}</span>
          <el-input v-model="duroEditForm.app_version" maxlength="200" />
        </label>
        <label class="add-version-field">
          <span>{{ t('versions.testVersions.firmwareVersion') }}</span>
          <el-input v-model="duroEditForm.firmware_version" maxlength="200" />
        </label>
        <label class="add-version-field">
          <span>{{ t('versions.testVersions.commitHashId') }}</span>
          <el-input v-model="duroEditForm.test_commit_id" maxlength="40" :placeholder="t('versions.testVersions.commitIdHint')" />
        </label>
      </div>
      <template #footer>
        <el-button :disabled="duroEditSaving" @click="duroEditVisible = false">{{ t('common.actions.cancel') }}</el-button>
        <el-button :disabled="duroEditSaving || !editingDuroNode?.updated" @click="saveDuroEditor(true)">{{ t('versions.testVersions.restoreDuro') }}</el-button>
        <el-button type="primary" :loading="duroEditSaving" @click="saveDuroEditor(false)">{{ t('common.actions.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="comparisonDialogVisible"
      :title="comparisonDialogTitle"
      width="min(1240px, calc(100vw - 32px))"
      class="comparison-dialog"
    >
      <div v-if="!comparisonDialogGroups.length">{{ t('versions.testVersions.noComparisonRows') }}</div>
      <table v-for="group in comparisonDialogGroups" :key="group.rule.id" class="test-version-table comparison-detail-table">
        <thead>
          <tr>
            <th>{{ t('versions.testVersions.testField') }}</th>
            <template v-for="field in group.rule.fields" :key="field">
              <th class="comparison-reference">{{ t(comparisonHeaders[field].reference) }}</th>
              <th>{{ t(comparisonHeaders[field].queried) }}</th>
            </template>
            <th>{{ t('versions.testVersions.compareStatus') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in group.rows" :key="row.key">
            <td>{{ numberedTest(row.testName, row.ruleIndex, row.componentId) }}</td>
            <template v-for="field in group.rule.fields" :key="field">
              <td class="comparison-reference" :class="{ 'comparison-hash-cell': field === 'test_version' }" :title="row.target[field]">{{ row.target[field] }}</td>
              <td :class="{ 'comparison-hash-cell': field === 'test_version' }" :title="row.current[field]">{{ row.current[field] }}</td>
            </template>
            <td :title="row.statusHint"><el-tag size="small" :type="statusTagType(row.status)">{{ row.status }}</el-tag></td>
          </tr>
        </tbody>
      </table>
    </el-dialog>
  </main>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Box, CircleCheck, Clock, Connection, Delete, Download, Edit, FolderOpened, Loading, Plus, QuestionFilled, Refresh, Search, Setting, Tickets, Warning } from '@element-plus/icons-vue'
import AuthUserMenu from '@/components/AuthUserMenu.vue'
import { useAppLocale } from '@/i18n'
import {
  robotApi,
  type RobotInfo,
  type RobotVersionComparisonRule as ApiComparisonRule,
  type RobotVersionHistoryRecord,
  type RobotVersionProduct,
  type RobotVersionProductType,
  type RobotVersionTestEntry,
} from '@/scripts/api'
import { duroApi, type DuroVersionCatalogResponse, type DuroVersionComponent, type DuroVersionGroup, type DuroVersionSettingsUpdate } from '@/scripts/modules/version_modules/api/duro'
import { buildVersionCsv } from '@/scripts/modules/version_modules/csv'
import { displayTestVersion, shortCommitId } from '@/scripts/modules/version_modules/testVersion'
import { captureWithBarcode } from '@/scripts/modules/version_modules/capture'
import { useAuthStore } from '@/scripts/stores/auth'
import { useRobotScanStore } from '@/scripts/stores/robotScan'
import '@/styles/version_modules/version_modules.css'
import './test_versions.css'

type ActiveTab = 'duro' | 'test' | 'settings'
type ComparisonField = 'test_version' | 'app_version' | 'firmware'
const comparisonHeaders = {
  test_version: { reference: 'versions.testVersions.testReference', queried: 'versions.testVersions.testQueried' },
  app_version: { reference: 'versions.testVersions.apiReference', queried: 'versions.testVersions.apiQueried' },
  firmware: { reference: 'versions.testVersions.fwReference', queried: 'versions.testVersions.fwQueried' },
} as const
type CompareStatus = 'PASS' | 'FAIL' | 'TODO' | 'N/A'
type RuleTest = Pick<DuroVersionComponent, 'id' | 'name' | 'cpn'> & { comparison_enabled?: boolean }
const manualTestPrefix = 'manual:'

interface VersionTreeNode {
  key: string
  nodeType: 'product' | 'parent' | 'component'
  nodeTypeLabel?: string
  id: string
  product_id?: string
  parent_id?: string
  comparison_enabled?: boolean
  updated?: boolean
  original_versions?: Record<string, string | null>
  cpn?: string | null
  name: string
  category?: string | null
  revision?: string | null
  app_version?: string | null
  firmware_version?: string | null
  test_commit_hash?: string | null
  test_commit_id?: string | null
  test_tag?: string | null
  description: string
  source_text: string
  children: VersionTreeNode[]
}

interface DuroProductOption {
  id: string
  label: string
  name: string
  cpn?: string | null
}

interface BarcodeTableRow {
  id: string
  barcode: string
  product_name: string
  product_type: string
  robot_ip: string
  defaultTestKey: string
  testOptions: Array<{ key: string; label: string }>
  activeTest: RobotVersionTestEntry
  appVersion: string
  firmware: string
  compareStatus: CompareStatus
  queriedBy: string
  record: RobotVersionHistoryRecord
}

interface ComparisonRule {
  componentIds?: string[]
  id: string
  productType: RobotVersionProductType
  productName: string
  duroProductId: string
  duroProductLabel: string
  duroParentId: string
  duroParentLabel: string
  testNames: string[]
  fields: ComparisonField[]
}

interface ComparisonDialogRow {
  entry?: RobotVersionTestEntry
  ruleIndex: number
  componentId?: string
  key: string
  testName: string
  statusHint: string
  current: Record<ComparisonField, string>
  target: Record<ComparisonField, string>
  status: CompareStatus
}

const { locale, t } = useAppLocale()
const robotScanStore = useRobotScanStore()
const authStore = useAuthStore()
const savingDuroKeys = ref<Set<string>>(new Set())
const duroEditVisible = ref(false)
const duroEditSaving = ref(false)
const editingDuroNode = ref<VersionTreeNode | null>(null)
const duroEditForm = reactive({ app_version: '', firmware_version: '', test_commit_id: '' })

const activeTab = ref<ActiveTab>('duro')
const duroLoading = ref(false)
const duroError = ref('')
const duroSearch = ref('')
const duroCatalog = ref<DuroVersionCatalogResponse | null>(null)
const testLoading = ref(false)
const testError = ref('')
const testSearch = ref('')
const testRecords = ref<RobotVersionHistoryRecord[]>([])
const selectedTestKeyByRecord = ref<Record<string, string>>({})
const deletingVersionRecordIds = ref<Set<string>>(new Set())
const treeProps = { label: 'name', children: 'children' }

const addDialogVisible = ref(false)
const addDialogError = ref('')
const addCaptureLoading = ref(false)
const versionProducts = ref<RobotVersionProduct[]>([])
const versionProductsLoading = ref(false)
const deviceListLoading = ref(false)
const deviceListRefreshing = ref(false)
const addForm = reactive({
  productId: '',
  parentId: '',
  productType: '' as RobotVersionProductType | '',
  componentId: '',
  deviceIp: '',
  manual: false,
  manualIp: '',
  queriedBy: '',
})
const comparisonRules = ref<ComparisonRule[]>([])
const copyingRules = reactive(new Set<string>())
const comparisonRulesLoading = ref(false)
const ruleDialogVisible = ref(false)
const editingRuleId = ref('')
const ruleForm = reactive({
  productType: '' as RobotVersionProductType | '',
  duroProductId: '',
  duroParentId: '',
  componentIds: [] as string[],
  manualTest: '',
  fields: ['test_version', 'app_version', 'firmware'] as ComparisonField[],
})
const comparisonDialogVisible = ref(false)
const comparisonDialogTitle = ref('')
const comparisonDialogGroups = ref<Array<{ rule: ComparisonRule; rows: ComparisonDialogRow[] }>>([])

const versionTreeData = computed(() => filteredGroups.value.map((group) => buildTree(group)))
const expansionStorageKey = 'production-scripts:duro-version-expanded'
const expandedTreeKeys = ref<string[]>(readTreeExpansion())
const sourceReady = computed(() => {
  if (activeTab.value === 'duro') return Boolean(duroCatalog.value)
  if (activeTab.value === 'test') return Boolean(testRecords.value.length)
  return true
})
const activeSourceLabel = computed(() => {
  if (activeTab.value === 'duro') return t('versions.testVersions.duroSource')
  if (activeTab.value === 'test') return t('versions.testVersions.testSource')
  return 'Compare Setting'
})

const filteredGroups = computed(() => {
  const keyword = duroSearch.value.trim().toLocaleLowerCase()
  if (!keyword) return duroCatalog.value?.groups ?? []
  return (duroCatalog.value?.groups ?? []).filter((group) => {
    const values = [group.product_cpn, group.product_name, group.parent_cpn, group.parent_name, group.parent_description]
    return [...values, ...group.children.flatMap((child) => [child.cpn, child.name, child.description, child.app_version, child.firmware_version, child.test_commit_hash, child.test_commit_id, child.test_tag])]
      .filter(Boolean)
      .some((value) => String(value).toLocaleLowerCase().includes(keyword))
  })
})

const duroProductOptions = computed<DuroProductOption[]>(() => {
  const map = new Map<string, DuroProductOption>()
  for (const group of duroCatalog.value?.groups ?? []) {
    if (map.has(group.product_id)) continue
    const name = group.product_name || group.product_cpn || group.product_id
    map.set(group.product_id, {
      id: group.product_id,
      name,
      cpn: group.product_cpn,
      label: group.product_cpn ? `${group.product_cpn} · ${name}` : name,
    })
  }
  return [...map.values()].sort((a, b) => a.label.localeCompare(b.label))
})

const selectedProductGroups = computed(() => (
  (duroCatalog.value?.groups ?? []).filter((group) => group.product_id === addForm.productId)
))

const selectedSoftwareFirmwareGroup = computed(() => (
  selectedProductGroups.value.find((group) => group.parent_id === addForm.parentId) || null
))

const selectedCaptureProduct = computed(() => (
  versionProducts.value.find((product) => product.key === addForm.productType) || null
))

const captureRules = computed(() => {
  const product = selectedCaptureProduct.value
  const group = selectedSoftwareFirmwareGroup.value
  if (!product || !group || comparisonRulesLoading.value) return []
  return rulesForProduct(product.key)
    .filter(rule => rule.duroProductId === group.product_id && rule.duroParentId === group.parent_id)
})

const captureTestOptions = computed(() => configuredTests(selectedSoftwareFirmwareGroup.value, captureRules.value))

function configuredTests(group: DuroVersionGroup | null, rules: ComparisonRule[]) {
  if (!group) return []
  const options = new Map<string, RuleTest & { label: string }>()
  for (const rule of rules) {
    ruleComponents(group, rule).forEach((child, ruleIndex) => {
      if (!child || child.comparison_enabled === false || options.has(child.id)) return
      const label = numberedTest(rule.testNames[ruleIndex], ruleIndex, child.id)
      options.set(child.id, { ...child, label })
    })
  }
  return [...options.values()]
}

const selectedTest = computed(() => captureTestOptions.value.find(child => child.id === addForm.componentId))
const onlineDevices = computed<RobotInfo[]>(() => robotScanStore.scanResult?.online_robots ?? [])
const selectedDevice = computed(() => onlineDevices.value.find(robot => robot.ip === addForm.deviceIp))
const captureIp = computed(() => addForm.manual ? addForm.manualIp.trim() : selectedDevice.value?.ip || '')
const referenceChildren = computed(() => {
  const child = referenceForTest(selectedSoftwareFirmwareGroup.value, selectedTest.value)
  return child && child.comparison_enabled !== false ? [child] : []
})

const ruleDuroGroups = computed(() => (
  (duroCatalog.value?.groups ?? []).filter((group) => group.product_id === ruleForm.duroProductId)
))

const selectedRuleDuroGroup = computed(() => (
  ruleDuroGroups.value.find((group) => group.parent_id === ruleForm.duroParentId) || null
))

const ruleTestOptions = computed<RuleTest[]>(() => [
  ...(selectedRuleDuroGroup.value?.children.filter(child => child.comparison_enabled !== false) ?? []),
  ...ruleForm.componentIds.filter(id => id.startsWith(manualTestPrefix)).map(manualTest),
])

const canAddManualTest = computed(() => {
  const name = ruleForm.manualTest.trim().toLowerCase()
  return Boolean(selectedRuleDuroGroup.value && name && ruleForm.componentIds.length < 50
    && !ruleTestOptions.value.some(child => componentName(child).toLowerCase() === name))
})

const canSaveRule = computed(() => (
  Boolean(ruleForm.productType && ruleForm.duroProductId && ruleForm.duroParentId)
  && ruleForm.componentIds.length > 0
  && !ruleForm.manualTest.trim()
  && ruleForm.componentIds.every(id => ruleTestOptions.value.some(child => child.id === id))
  && ruleForm.fields.length > 0
))

const canCaptureVersion = computed(() => (
  Boolean(selectedTest.value)
  && validDeviceIp(captureIp.value)
  && Boolean(addForm.queriedBy.trim())
  && !testLoading.value
  && !addCaptureLoading.value
))

const ruleTestLabels = computed(() => {
  const labels = new Map<string, { index: number; label: string }>()
  for (const rule of comparisonRules.value) {
    const scope = [rule.productType, rule.duroProductId, rule.duroParentId]
    rule.testNames.forEach((name, index) => {
      const id = rule.componentIds?.[index]
      const key = JSON.stringify([...scope, id || name])
      if (!labels.has(key)) labels.set(key, { index, label: numberedTest(name, index, id) })
    })
  }
  return labels
})

const barcodeRows = computed<BarcodeTableRow[]>(() => (
  testRecords.value.map((record) => {
    const testEntries = Object.entries(record.tests || {})
    const id = record._id || record.barcode
    const selected = selectedTestKeyByRecord.value[id]
    const defaultTestKey = (record.tests?.[selected] && selected)
      || latestTestKey(testEntries)
      || testEntries[0]?.[0]
      || ''
    const activeEntry = testEntries.find(([key]) => key === defaultTestKey)?.[1]
      || testEntries[0]?.[1]
      || emptyTestEntry(record)
    return {
      id,
      barcode: record.barcode,
      product_name: formatVersionProductName(record.product_type, record.product_name),
      product_type: record.product_type,
      robot_ip: record.robot_ip,
      defaultTestKey,
      testOptions: testEntries.map(([key, test]) => {
        const scope = [record.product_type, test.duro_product_id, test.duro_parent_id, test.duro_component_id || test.test_name]
        const option = ruleTestLabels.value.get(JSON.stringify(scope))
        return { key, label: option?.label ?? numberedTest(test.test_name || key, -1, test.duro_component_id), index: option?.index ?? -1 }
      }).sort((left, right) => left.index - right.index),
      activeTest: activeEntry,
      appVersion: appVersionFromTest(activeEntry),
      firmware: firmwareSummary(activeEntry, record.product_type),
      compareStatus: compareRecordStatus(record, activeEntry),
      queriedBy: record.queried_by || record.tests?.[latestTestKey(testEntries)]?.queried_by || '—',
      record,
    }
  })
))

const filteredBarcodeRows = computed(() => {
  const keyword = testSearch.value.trim().toLocaleLowerCase()
  if (!keyword) return barcodeRows.value
  return barcodeRows.value.filter((row) => {
    const haystack = [
      row.barcode,
      row.product_name,
      row.robot_ip,
      row.activeTest.test_name,
      row.activeTest.test_version,
      displayTestVersion(row.activeTest),
      row.appVersion,
      row.firmware,
      row.queriedBy,
      ...row.testOptions.map((option) => option.label),
    ]
    return haystack.some((value) => String(value || '').toLocaleLowerCase().includes(keyword))
  })
})

function legacyAlertCount(record: RobotVersionHistoryRecord): number {
  if (!Object.values(record.tests || {}).some(entry => !entry.comparison_status)) return 0
  const failed = new Set<RobotVersionTestEntry>()
  for (const rule of rulesForProduct(record.product_type)) {
    for (const row of comparisonRowsForRule(record, rule)) {
      if (row.status === 'FAIL' && row.entry && !row.entry.comparison_status) failed.add(row.entry)
    }
  }
  return failed.size
}

const dashboard = computed(() => {
  const rows = filteredBarcodeRows.value
  const counts = { PASS: 0, FAIL: 0, TODO: 0, 'N/A': 0 }
  const types = new Set<string>()
  let alerts = 0
  let affected = 0
  for (const row of rows) {
    types.add(row.product_type)
    counts[row.compareStatus]++
    const failures = (row.record.alert_count ?? 0) + legacyAlertCount(row.record)
    alerts += failures
    if (failures) affected++
  }
  const completed = counts.PASS + counts.FAIL
  return {
    total: rows.length, types: types.size, pass: counts.PASS, fail: counts.FAIL,
    todo: counts.TODO, excluded: counts['N/A'], alerts, affected,
    rate: completed ? (100 * counts.PASS / completed).toFixed(1) + '%' : '—',
  }
})

async function loadDuro(refresh = false): Promise<void> {
  if (duroLoading.value) return
  duroLoading.value = true
  duroError.value = ''
  try {
    const response = await duroApi.versionCatalog(refresh)
    duroCatalog.value = response.data
    if (refresh) ElMessage.success(t('versions.testVersions.duroRefreshed'))
  } catch (error: any) {
    duroError.value = error?.response?.data?.detail?.message || error?.response?.data?.detail || error?.message || t('versions.testVersions.loadFailed')
  } finally {
    duroLoading.value = false
  }
}

async function loadTestVersions(refresh = false): Promise<void> {
  if (testLoading.value) return
  testLoading.value = true
  testError.value = ''
  try {
    const records: RobotVersionHistoryRecord[] = []
    for (let page = 1; ; page++) {
      const response = await robotApi.getVersionHistory({ page, page_size: 500 })
      records.push(...response.data.records)
      if (!response.data.records.length || records.length >= response.data.total) break
    }
    testRecords.value = records
    if (refresh) ElMessage.success(t('versions.testVersions.testRefreshed'))
  } catch (error: any) {
    testError.value = error?.response?.data?.detail?.message || error?.response?.data?.detail || error?.message || t('versions.testVersions.loadFailed')
    testRecords.value = []
  } finally {
    testLoading.value = false
  }
}

async function deleteVersionRecord(row: BarcodeTableRow): Promise<void> {
  if (!row.record._id || deletingVersionRecordIds.value.has(row.id)) return
  const recordLabel = `${row.product_name} · ${row.barcode}`
  try {
    await ElMessageBox.confirm(
      t('versions.testVersions.deleteRecordConfirm', { record: recordLabel }),
      t('common.actions.delete'),
      {
        confirmButtonText: t('common.actions.delete'),
        cancelButtonText: t('common.actions.cancel'),
        type: 'warning',
      },
    )
  } catch {
    return
  }

  deletingVersionRecordIds.value = new Set([...deletingVersionRecordIds.value, row.id])
  try {
    await robotApi.deleteVersionHistoryRecord(row.record._id)
    testRecords.value = testRecords.value.filter((record) => record._id !== row.record._id)
    delete selectedTestKeyByRecord.value[row.id]
    ElMessage.success(t('versions.testVersions.deleteRecordSuccess'))
  } catch (error: any) {
    ElMessage.error(normalizeError(error) || t('versions.testVersions.deleteRecordFailed'))
  } finally {
    const nextDeleting = new Set(deletingVersionRecordIds.value)
    nextDeleting.delete(row.id)
    deletingVersionRecordIds.value = nextDeleting
  }
}

function selectTab(tab: ActiveTab): void {
  activeTab.value = tab
  if (tab === 'test' && !testRecords.value.length && !testLoading.value) void loadTestVersions()
  if (tab === 'settings') {
    if (!duroCatalog.value && !duroLoading.value) void loadDuro()
    void loadVersionProducts()
    void loadComparisonRules()
  }
}

function refreshActive(): void {
  if (activeTab.value === 'duro') void loadDuro(true)
  else void loadTestVersions(true)
}

async function openAddVersionDialog(): Promise<void> {
  addDialogVisible.value = true
  addDialogError.value = ''
  addForm.queriedBy = authStore.user?.display_name || authStore.user?.username || ''
  await Promise.all([
    duroCatalog.value ? Promise.resolve() : loadDuro(),
    loadVersionProducts(),
    loadComparisonRules(),
    loadDeviceList(),
  ])
}

function resetAddDialog(): void {
  addForm.productId = ''
  addForm.parentId = ''
  addForm.productType = ''
  addForm.componentId = ''
  addForm.deviceIp = ''
  addForm.manual = false
  addForm.manualIp = ''
  addForm.queriedBy = ''
  addDialogError.value = ''
}

async function loadComparisonRules(): Promise<void> {
  if (comparisonRulesLoading.value) return
  comparisonRulesLoading.value = true
  try {
    const response = await robotApi.getVersionComparisonRules()
    comparisonRules.value = response.data.rules.map(mapApiRule)
  } catch (error: any) {
    comparisonRules.value = []
    ElMessage.error(normalizeError(error) || t('versions.testVersions.loadRulesFailed'))
  } finally {
    comparisonRulesLoading.value = false
    if (addDialogVisible.value && addForm.productType && !selectedTest.value) {
      onCaptureProductChange()
    }
  }
}

function addManualTest(): void {
  if (!canAddManualTest.value) return
  ruleForm.componentIds.push(manualTestPrefix + ruleForm.manualTest.trim())
  ruleForm.manualTest = ''
}

function resetRuleTests(): void {
  ruleForm.componentIds = []
  ruleForm.manualTest = ''
}

function onRuleDuroProductChange(): void {
  ruleForm.duroParentId = ''
  resetRuleTests()
}

function resetRuleForm(): void {
  editingRuleId.value = ''
  ruleForm.productType = ''
  ruleForm.duroProductId = ''
  ruleForm.duroParentId = ''
  resetRuleTests()
  ruleForm.fields = ['test_version', 'app_version', 'firmware']
}

async function saveComparisonRule(): Promise<void> {
  if (!canSaveRule.value || !ruleForm.productType) return
  const product = versionProducts.value.find((item) => item.key === ruleForm.productType)
  const duroProduct = duroProductOptions.value.find((item) => item.id === ruleForm.duroProductId)
  const duroGroup = selectedRuleDuroGroup.value
  const children = ruleForm.componentIds.map(id => ruleTestOptions.value.find(child => child.id === id)!)
  const payload = {
    product_type: ruleForm.productType,
    product_name: formatVersionProductName(ruleForm.productType, product?.label),
    duro_product_id: ruleForm.duroProductId,
    duro_product_label: duroProduct?.label || ruleForm.duroProductId,
    duro_parent_id: ruleForm.duroParentId,
    duro_parent_label: duroGroup ? softwareFirmwareLabel(duroGroup) : ruleForm.duroParentId,
    test_names: children.map(componentName),
    duro_component_ids: children.map(child => child.id),
    fields: [...ruleForm.fields],
  }
  try {
    if (editingRuleId.value) {
      const response = await robotApi.updateVersionComparisonRule(editingRuleId.value, payload)
      const rule = mapApiRule(response.data)
      const index = comparisonRules.value.findIndex((item) => item.id === rule.id)
      if (index >= 0) comparisonRules.value.splice(index, 1, rule)
    } else {
      const response = await robotApi.createVersionComparisonRule(payload)
      comparisonRules.value.unshift(mapApiRule(response.data))
    }
    resetRuleForm()
    ruleDialogVisible.value = false
  } catch (error: any) {
    ElMessage.error(normalizeError(error) || t('versions.testVersions.saveRuleFailed'))
  }
}

async function openRuleDialog(rule?: ComparisonRule): Promise<void> {
  await Promise.all([
    duroCatalog.value ? Promise.resolve() : loadDuro(),
    loadVersionProducts(),
  ])
  resetRuleForm()
  if (rule) {
    editingRuleId.value = rule.id
    ruleForm.productType = rule.productType
    ruleForm.duroProductId = rule.duroProductId
    ruleForm.duroParentId = rule.duroParentId
    ruleForm.componentIds = ruleComponents(selectedRuleDuroGroup.value, rule)
      .flatMap(child => child && child.comparison_enabled !== false ? [child.id] : [])
    ruleForm.fields = [...rule.fields]
  }
  ruleDialogVisible.value = true
}

async function copyComparisonRule(rule: ComparisonRule): Promise<void> {
  if (copyingRules.has(rule.id)) return
  copyingRules.add(rule.id)
  try {
    const { data } = await robotApi.createVersionComparisonRule({
      product_type: rule.productType,
      product_name: rule.productName,
      duro_product_id: rule.duroProductId,
      duro_product_label: rule.duroProductLabel,
      duro_parent_id: rule.duroParentId,
      duro_parent_label: rule.duroParentLabel,
      test_names: [...rule.testNames],
      duro_component_ids: rule.componentIds ? [...rule.componentIds] : undefined,
      fields: [...rule.fields],
    })
    comparisonRules.value.unshift(mapApiRule(data))
    ElMessage.success(t('versions.testVersions.ruleCopied'))
  } catch (error: any) {
    ElMessage.error(normalizeError(error) || t('versions.testVersions.saveRuleFailed'))
  } finally {
    copyingRules.delete(rule.id)
  }
}

async function deleteComparisonRule(ruleId: string): Promise<void> {
  try {
    await robotApi.deleteVersionComparisonRule(ruleId)
    comparisonRules.value = comparisonRules.value.filter((rule) => rule.id !== ruleId)
    if (editingRuleId.value === ruleId) resetRuleForm()
  } catch (error: any) {
    ElMessage.error(normalizeError(error) || t('versions.testVersions.deleteRuleFailed'))
  }
}

function mapApiRule(rule: ApiComparisonRule): ComparisonRule {
  return {
    id: rule._id,
    productType: rule.product_type,
    productName: rule.product_name,
    duroProductId: rule.duro_product_id,
    duroProductLabel: rule.duro_product_label,
    duroParentId: rule.duro_parent_id,
    duroParentLabel: rule.duro_parent_label,
    testNames: rule.test_names || [],
    ...(rule.duro_component_ids?.length ? { componentIds: rule.duro_component_ids } : {}),
    fields: rule.fields || [],
  }
}

function onAddProductChange(): void {
  addForm.parentId = ''
  addForm.productType = ''
  addForm.componentId = ''
  addDialogError.value = ''
  const groups = selectedProductGroups.value
  if (groups.length === 1) {
    addForm.parentId = groups[0].parent_id
    onAddParentChange()
  }
}

function onAddParentChange(): void {
  addDialogError.value = ''
  const inferred = inferProductType(selectedSoftwareFirmwareGroup.value)
  if (inferred) {
    addForm.productType = inferred
    onCaptureProductChange()
  } else {
    addForm.productType = ''
    addForm.componentId = ''
    addDialogError.value = t('versions.testVersions.inferCaptureProductFailed')
  }
}

function onCaptureProductChange(): void {
  addDialogError.value = ''
  addForm.componentId = captureTestOptions.value[0]?.id || ''
}

async function loadVersionProducts(): Promise<void> {
  if (versionProducts.value.length || versionProductsLoading.value) return
  versionProductsLoading.value = true
  try {
    const response = await robotApi.getVersionProducts()
    versionProducts.value = response.data.products
    if (addDialogVisible.value && addForm.productType && !selectedTest.value) onCaptureProductChange()
  } catch (error: any) {
    addDialogError.value = normalizeError(error) || t('versions.testVersions.loadCaptureOptionsFailed')
  } finally {
    versionProductsLoading.value = false
  }
}

async function loadDeviceList(): Promise<void> {
  if (deviceListLoading.value) return
  deviceListLoading.value = true
  try {
    robotScanStore.loadFromCache()
    await robotScanStore.loadCachedScan()
  } catch (error: any) {
    if (!onlineDevices.value.length) {
      addDialogError.value = normalizeError(error) || t('versions.testVersions.loadDevicesFailed')
    }
  } finally {
    deviceListLoading.value = false
  }
}

async function refreshDeviceList(): Promise<void> {
  if (deviceListRefreshing.value) return
  deviceListRefreshing.value = true
  addDialogError.value = ''
  try {
    await robotScanStore.refreshScan()
    ElMessage.success(t('versions.testVersions.devicesRefreshed', { count: onlineDevices.value.length }))
  } catch (error: any) {
    addDialogError.value = normalizeError(error) || t('versions.testVersions.loadDevicesFailed')
  } finally {
    deviceListRefreshing.value = false
  }
}

async function captureAddVersion(): Promise<void> {
  const child = selectedTest.value
  if (!canCaptureVersion.value || !addForm.productType || !child) return
  const byId = captureRules.value.some(rule => rule.componentIds?.includes(child.id))
  const legacyName = captureRules.value.filter(rule => !rule.componentIds).flatMap(rule => rule.testNames)
    .find(name => duroSectionForTest(selectedSoftwareFirmwareGroup.value, name)?.id === child.id)
  const testName = byId ? componentName(child) : legacyName
  if (!testName) return
  addCaptureLoading.value = true
  addDialogError.value = ''
  try {
    const result = await captureWithBarcode({
      ip: captureIp.value,
      port: addForm.manual ? 31950 : selectedDevice.value?.port ?? 31950,
      duro_product_id: addForm.productId,
      duro_parent_id: addForm.parentId,
      product_type: addForm.productType,
      test_name: testName,
      ...(byId ? { duro_component_id: child.id } : {}),
      queried_by: addForm.queriedBy.trim(),
    })
    if (!result) return
    const saved = result.record
    testRecords.value = [saved, ...testRecords.value.filter(record => record._id !== saved._id)]
    selectedTestKeyByRecord.value[saved._id] = result.test_key
    const status = captureComparisonStatus(saved, child.id)
    addDialogVisible.value = false
    const summary = `${t('versions.testVersions.versionSaved')} · ${saved.barcode} · ${child.label}`
    const instruction = status === 'FAIL' ? t('versions.testVersions.stopTest')
      : status === 'PASS' ? '' : t('versions.testVersions.comparisonIncomplete')
    const confirmation = ElMessageBox.alert(
      instruction ? `${instruction}\n${summary}` : summary,
      `${t('versions.testVersions.captureComparison')} · ${status}`,
      {
        type: status === 'FAIL' ? 'error' : status === 'PASS' ? 'success' : 'warning',
        confirmButtonText: t('common.actions.confirm'),
        showClose: false,
        closeOnClickModal: false,
        closeOnPressEscape: false,
      },
    )
    await Promise.all([confirmation, saveComparisonResult(saved, result.test_key, status, result.previous_test)])
  } catch (error: any) {
    addDialogError.value = normalizeError(error) || t('versions.testVersions.readVersionFailed')
  } finally {
    addCaptureLoading.value = false
  }
}

async function saveComparisonResult(
  saved: RobotVersionHistoryRecord, key: string, status: CompareStatus, previous?: RobotVersionTestEntry | null,
): Promise<void> {
  const entry = saved.tests[key]
  if (!entry?.queried_at) return
  try {
    const previousFailed = !!previous && legacyAlertCount({ ...saved, tests: { [key]: previous } }) > 0
    const response = await robotApi.recordVersionComparison(saved._id, {
      test_key: key, queried_at: entry.queried_at, status, previous_failed: previousFailed,
    })
    const current = testRecords.value.find(record => record._id === saved._id)
    if (current?.tests[key]?.queried_at === entry.queried_at) {
      current.tests[key].comparison_status = status
      current.alert_count = response.data.alert_count
    }
  } catch {
    ElMessage.warning(t('versions.testVersions.dashboard.saveFailed'))
  }
}

function inferProductType(group: DuroVersionGroup | null): RobotVersionProductType | null {
  if (!group) return null
  const text = `${group.product_name} ${group.parent_name}`.toLocaleLowerCase()
  if (text.includes('gripper')) return 'gripper'
  if (text.includes('pipette') || text.includes('p1000') || text.includes('p200') || text.includes('p50') || text.includes('p20')) {
    if (/\b96\b|\b96(?:ch|lv)/.test(text)) {
      return /200|low[ -]volume|96lv/.test(text) ? 'pipette_96_channels_200ul' : 'pipette_96_channels_1000ul'
    }
    if (/\b8[ -]?ch|\bmulti/.test(text)) return 'pipette_8_channels'
    return text.includes('single') ? 'pipette_single_channel' : null
  }
  if (text.includes('robot') || text.includes('flex') || text.includes('ot-3') || text.includes('ot3') || text.includes('gantry')) {
    return 'robot'
  }
  return null
}

function numberedTest(name: string, index: number, componentId?: string): string {
  const text = name.trim().replace(/^\d+\.\s+/, '')
  const test = componentId?.startsWith(manualTestPrefix) ? text : text
    .replace(/^\d{3}-\d{5}\s*[·:–—-]\s*/, '')
    .replace(/^(?:flex robot|gen\s*3\s+(?:gripper|(?:single|multi) pipette(?:\s*-\s*peek)?|96[- ]?(?:ch|lv)(?: pipette)?))\s*(?:[-–—]\s*|\s+)/i, '')
    .replace(/[\s-]+touch\s*points?$/i, '')
  const prefix = index < 0 ? name.match(/^\s*\d+\.\s+/)?.[0] || '' : `${index + 1}. `
  return prefix + (test || text)
}

function manualTest(id: string): RuleTest {
  return { id, name: id.slice(manualTestPrefix.length) }
}

function componentName(child: RuleTest): string {
  return child.name.trim() || child.cpn || child.id
}

function ruleComponents(group: DuroVersionGroup | null, rule: ComparisonRule): (RuleTest | null)[] {
  return rule.testNames.map((name, index) => {
    const id = rule.componentIds?.[index]
    if (!id) return duroSectionForTest(group, name)
    if (id.startsWith(manualTestPrefix)) return manualTest(id)
    return group?.children.find(child => child.id === id) ?? null
  })
}

function referenceForTest(group: DuroVersionGroup | null, test?: RuleTest | null) {
  if (!group || !test) return null
  return test.id.startsWith(manualTestPrefix)
    ? duroSectionForTest(group, test.name)
    : group.children.find(child => child.id === test.id)
}

function sectionName(value: string): string {
  return value.toLowerCase()
    .replace(/^\s*\d+\.\s*/, '')
    .replace(/&/g, ' and ')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
    .replace(/ touch ?points?$/, '')
}

function duroSectionForTest(group: DuroVersionGroup | null, testName: string): DuroVersionComponent | null {
  const section = sectionName(testName)
  if (!group || !section) return null
  const matches = group.children.filter(child => {
    const name = child.name.split(/\s+[-–—]\s+/).pop() || ''
    return sectionName(name).replace(/^gen\s*3 96\s*(ch|lv) /, '') === section
  })
  return matches.length === 1 ? matches[0] : null
}

function softwareFirmwareLabel(group: DuroVersionGroup): string {
  const name = group.parent_name || group.parent_cpn || group.parent_id
  return group.parent_cpn ? `${group.parent_cpn} · ${name}` : name
}

function deviceLabel(robot: RobotInfo): string {
  const parts = [robot.ip]
  if (robot.name) parts.push(robot.name)
  if (robot.serial_number) parts.push(robot.serial_number)
  return parts.join(' · ')
}

function latestTestKey(entries: Array<[string, RobotVersionTestEntry]>): string {
  if (!entries.length) return ''
  return [...entries].sort((a, b) => {
    const left = Date.parse(a[1].queried_at || '') || 0
    const right = Date.parse(b[1].queried_at || '') || 0
    return right - left
  })[0][0]
}

function emptyTestEntry(record: RobotVersionHistoryRecord): RobotVersionTestEntry {
  return {
    test_name: '',
    sn: record.barcode,
    robot_ip: record.robot_ip,
    test_version: '',
    queried_at: record.updated_at,
  }
}

function appVersionFromTest(test: RobotVersionTestEntry): string {
  const robot = test.robot || {}
  const apiVersion = robot.api_version
  if (typeof apiVersion === 'string' && apiVersion.trim()) return displayVersion(apiVersion)
  return '—'
}

function firmwareSummary(test: RobotVersionTestEntry, productType: RobotVersionProductType): string {
  if (productType !== 'robot') return displayVersion(test.instrument?.firmware_version)
  const robot = test.robot || {}
  const fwVersion = robot.fw_version
  if (typeof fwVersion === 'string' && fwVersion.trim()) return displayVersion(fwVersion)
  const versions = test.subsystems?.map(item => item.firmware_version?.trim() || '').filter(Boolean) ?? []
  return displayVersion(versions.find(version => normalizeComparable(version) !== 'n/a') ?? versions[0])
}

function rulesForProduct(productType: string): ComparisonRule[] {
  return comparisonRules.value.filter((rule) => rule.productType === productType)
}

function captureComparisonStatus(record: RobotVersionHistoryRecord, componentId: string): CompareStatus {
  const rows = captureRules.value.flatMap(rule => comparisonRowsForRule(record, rule))
    .filter(row => row.componentId === componentId && row.status !== 'N/A')
  if (rows.some(row => row.status === 'FAIL')) return 'FAIL'
  if (rows.some(row => row.status === 'TODO')) return 'TODO'
  return rows.length ? 'PASS' : 'N/A'
}

function comparisonGroups(record: RobotVersionHistoryRecord, active: RobotVersionTestEntry) {
  const rules = rulesForProduct(record.product_type)
  const scoped = rules.filter(rule => {
    if (active.duro_product_id && active.duro_parent_id) {
      return rule.duroProductId === active.duro_product_id && rule.duroParentId === active.duro_parent_id
    }
    return rule.testNames.includes(active.test_name)
  })
  return scoped.map(rule => ({ rule, rows: comparisonRowsForRule(record, rule) }))
    .filter(group => group.rows.length)
}

function compareRecordStatus(record: RobotVersionHistoryRecord, active: RobotVersionTestEntry): CompareStatus {
  const rows = comparisonGroups(record, active).flatMap(group => group.rows).filter(row => row.status !== 'N/A')
  if (rows.some((row) => row.status === 'TODO')) return 'TODO'
  if (rows.some((row) => row.status === 'FAIL')) return 'FAIL'
  return rows.length ? 'PASS' : 'N/A'
}

function comparisonRowsForRule(record: RobotVersionHistoryRecord, rule: ComparisonRule): ComparisonDialogRow[] {
  const group = (duroCatalog.value?.groups ?? []).find(item => item.product_id === rule.duroProductId && item.parent_id === rule.duroParentId)
  const entries = Object.values(record.tests || {})
  const belongsToGroup = (entry: RobotVersionTestEntry) =>
    entry.duro_product_id === rule.duroProductId && entry.duro_parent_id === rule.duroParentId
  const scopedEntries = entries.filter(belongsToGroup)
  const legacyEntries = entries.filter(entry => !entry.duro_product_id && !entry.duro_parent_id)
  if (entries.length && !scopedEntries.length && !legacyEntries.length) return []
  return ruleComponents(group ?? null, rule).flatMap((section, index) => {
    const testName = rule.testNames[index]
    const componentId = rule.componentIds?.[index] || section?.id
    const matchesName = (item: RobotVersionTestEntry) => !item.duro_component_id
      && (item.test_name === testName || (section && duroSectionForTest(group ?? null, item.test_name)?.id === section.id))
    const entry = scopedEntries.find(item => componentId && item.duro_component_id === componentId)
      ?? scopedEntries.find(matchesName) ?? legacyEntries.find(matchesName)
    const ambiguousProduct = entry && !entry.duro_product_id && rulesForProduct(record.product_type)
      .some(other => other.testNames.includes(testName)
        && (other.duroProductId !== rule.duroProductId || other.duroParentId !== rule.duroParentId))
    const child = ambiguousProduct ? null : referenceForTest(group ?? null, section)
    const target = {
      test_version: shortCommitId(child?.test_commit_id),
      app_version: displayVersion(child?.app_version),
      firmware: displayVersion(child?.firmware_version),
    }
    const current = entry ? entryVersions(entry, record.product_type) : blankVersions()
    let status: CompareStatus = 'TODO'
    if (child?.comparison_enabled === false) {
      status = 'N/A'
    } else if (entry && child) {
      const compared = rule.fields
        .filter(field => normalizeComparable(current[field]) !== 'n/a' && !['-', '—'].includes(target[field]))
        .map(field => ({
          field,
          current: normalizeComparableForField(current[field], field),
          target: normalizeComparableForField(target[field], field),
        }))
      const hasMissing = compared.some((item) => !item.current || !item.target)
      const hasMismatch = compared.some(({ current, target }) => current && target && current !== target)
      const hasMissingTestHash = compared.some((item) => item.field === 'test_version' && item.target && !item.current)
      status = hasMissingTestHash || hasMismatch ? 'FAIL' : hasMissing ? 'TODO' : 'PASS'
    }
    return {
      key: `${rule.id}:${index}`,
      entry,
      ruleIndex: index,
      componentId,
      testName,
      statusHint: !child ? t('versions.testVersions.unmatchedSection')
        : status === 'N/A' ? t('versions.testVersions.excludedFromComparison') : '',
      current,
      target,
      status,
    }
  })
}

function entryVersions(entry: RobotVersionTestEntry, productType: RobotVersionProductType): Record<ComparisonField, string> {
  return {
    test_version: displayTestVersion(entry),
    app_version: appVersionFromTest(entry),
    firmware: firmwareSummary(entry, productType),
  }
}

function blankVersions(): Record<ComparisonField, string> {
  return { test_version: '—', app_version: '—', firmware: '—' }
}

function normalizeComparable(value: string): string {
  return String(value || '').trim().toLocaleLowerCase()
}

function normalizeComparableForField(value: string, field: ComparisonField): string {
  if (field !== 'test_version') {
    const version = normalizeComparable(displayVersion(value))
    return version === '—' || version === 'n/a' ? '' : version
  }
  const normalized = normalizeComparable(value)
  return /^[0-9a-f]{10}$/.test(normalized) ? normalized : ''
}

function displayVersion(value: string | null | undefined): string {
  const text = String(value || '').trim()
  if (!text || text === '—') return '—'
  return text.replace(/^v(?=\d)/i, '')
}

function fieldLabel(field: ComparisonField): string {
  if (field === 'test_version') return t('versions.testVersions.testVersion')
  if (field === 'app_version') return t('versions.testVersions.apiVersion')
  return t('versions.testVersions.firmware')
}

function statusTagType(status: CompareStatus) {
  if (status === 'PASS') return 'success'
  if (status === 'FAIL') return 'danger'
  if (status === 'TODO') return 'warning'
  return 'info'
}

function openComparisonDialog(row: BarcodeTableRow): void {
  comparisonDialogTitle.value = `${row.product_name} · ${row.barcode}`
  comparisonDialogGroups.value = comparisonGroups(row.record, row.activeTest)
  comparisonDialogVisible.value = true
}

function formatVersionProductName(productType: string, fallback?: string | null): string {
  const labels: Record<string, string> = {
    robot: 'Robot',
    pipette_single_channel: 'Pipette Single Channel',
    pipette_8_channels: 'Pipette 8 Channels',
    pipette_96_channels_200ul: 'Pipette 96 Channels 200 µL',
    pipette_96_channels_1000ul: 'Pipette 96 Channels 1000 µL',
    gripper: 'Gripper',
  }
  if (labels[productType]) return labels[productType]
  return String(fallback || productType || '—').replace(/（.*?）/g, '').trim() || '—'
}

function normalizeError(error: any): string {
  return String(error?.response?.data?.detail?.message || error?.response?.data?.detail || error?.message || '').trim()
}

function validDeviceIp(value: string): boolean {
  const parts = value.trim().split('.')
  return parts.length === 4 && parts.every(part => /^(?:0|[1-9]\d{0,2})$/.test(part) && Number(part) <= 255)
}

function exportTestVersions(): void {
  const keys = ['product', 'barcode', 'testField', 'testVersion', 'apiVersion', 'firmware', 'compareStatus', 'queriedAt', 'lastQueriedBy', 'robotIp']
  const rows: unknown[][] = [keys.map(key => t(`versions.testVersions.${key}`))]
  for (const row of filteredBarcodeRows.value) {
    rows.push([row.product_name, row.barcode, row.activeTest.test_name, displayTestVersion(row.activeTest), row.appVersion, row.firmware, row.compareStatus, formatDate(row.activeTest.queried_at), row.queriedBy, row.activeTest.robot_ip])
  }
  const url = URL.createObjectURL(new Blob([buildVersionCsv(rows)], { type: 'text/csv;charset=utf-8;' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `test-versions-${new Date().toISOString().slice(0, 10)}.csv`
  link.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function duroSettingsKey(node: VersionTreeNode): string {
  return JSON.stringify([node.product_id, node.parent_id, node.id])
}

function applyDuroComponent(node: VersionTreeNode, component: DuroVersionComponent): void {
  if (!duroCatalog.value) return
  for (const group of duroCatalog.value.groups) {
    if (group.product_id !== node.product_id || group.parent_id !== node.parent_id) continue
    group.children = group.children.map(child => child.id === component.id ? component : child)
  }
}

async function toggleDuroComparison(node: VersionTreeNode, enabled: boolean): Promise<void> {
  const key = duroSettingsKey(node)
  if (savingDuroKeys.value.has(key) || !node.product_id || !node.parent_id) return
  savingDuroKeys.value = new Set([...savingDuroKeys.value, key])
  try {
    const { data } = await duroApi.updateVersionSettings({ product_id: node.product_id, parent_id: node.parent_id, component_id: node.id, comparison_enabled: enabled })
    applyDuroComponent(node, data)
  } catch (error: any) {
    ElMessage.error(normalizeError(error) || t('versions.testVersions.saveDuroFailed'))
  } finally {
    const pending = new Set(savingDuroKeys.value)
    pending.delete(key)
    savingDuroKeys.value = pending
  }
}

function openDuroEditor(node: VersionTreeNode): void {
  editingDuroNode.value = node
  duroEditForm.app_version = node.app_version || ''
  duroEditForm.firmware_version = node.firmware_version || ''
  duroEditForm.test_commit_id = node.test_commit_id || ''
  duroEditVisible.value = true
}

async function saveDuroEditor(reset: boolean): Promise<void> {
  const node = editingDuroNode.value
  if (!node?.product_id || !node.parent_id || duroEditSaving.value) return
  const commit = duroEditForm.test_commit_id.trim()
  if (!reset && commit && !/^[0-9a-fA-F]{7,40}$/.test(commit)) {
    ElMessage.error(t('versions.testVersions.commitIdHint'))
    return
  }
  const payload: DuroVersionSettingsUpdate = { product_id: node.product_id, parent_id: node.parent_id, component_id: node.id, reset_versions: reset }
  if (!reset) {
    for (const field of ['app_version', 'firmware_version', 'test_commit_id'] as const) {
      const value = duroEditForm[field].trim()
      if (value !== (node[field] || '')) payload[field] = value || null
    }
  }
  duroEditSaving.value = true
  try {
    const { data } = await duroApi.updateVersionSettings(payload)
    applyDuroComponent(node, data)
    duroEditVisible.value = false
    ElMessage.success(t('versions.testVersions.duroSettingsSaved'))
  } catch (error: any) {
    ElMessage.error(normalizeError(error) || t('versions.testVersions.saveDuroFailed'))
  } finally {
    duroEditSaving.value = false
  }
}

function buildTree(group: DuroVersionGroup): VersionTreeNode {
  const parent: VersionTreeNode = {
    key: `parent:${group.product_id}:${group.parent_id}`,
    nodeType: 'parent',
    nodeTypeLabel: 'Version parent',
    id: group.parent_id,
    cpn: `${group.product_cpn || group.product_id} -> ${group.parent_cpn || group.parent_id}`,
    name: `${group.product_name || 'Product'} -> ${group.parent_name || 'Version parent'}`,
    revision: group.parent_revision || group.product_revision,
    description: group.parent_description,
    source_text: group.parent_description,
    children: [],
  }
  const componentNodes = new Map<string, VersionTreeNode>()
  for (const child of group.children) {
    const path = child.path.length > 2 ? child.path.slice(2) : [child.cpn || child.id]
    let siblings = parent.children
    let parentKey = parent.key
    path.forEach((pathPart, index) => {
      const source = group.children.find((item) => (item.cpn || item.id) === pathPart && item.path.slice(2, index + 3).join('/') === path.slice(0, index + 1).join('/')) || (index === path.length - 1 ? child : null)
      if (!source) return
      const key = `${parentKey}/${source.id}`
      let node = componentNodes.get(key)
      if (!node) {
        node = {
          key,
          nodeType: 'component',
          id: source.id,
          product_id: group.product_id,
          parent_id: group.parent_id,
          comparison_enabled: source.comparison_enabled,
          updated: source.updated,
          original_versions: source.original_versions,
          cpn: source.cpn,
          name: source.name,
          category: source.category,
          revision: source.revision,
          app_version: source.app_version,
          firmware_version: source.firmware_version,
          test_commit_hash: source.test_commit_hash,
          test_commit_id: source.test_commit_id,
          test_tag: source.test_tag,
          description: source.description,
          source_text: source.source_text,
          children: [],
        }
        siblings.push(node)
        componentNodes.set(key, node)
      }
      siblings = node.children
      parentKey = key
    })
  }
  const keyword = duroSearch.value.trim().toLocaleLowerCase()
  return keyword ? (filterTree(parent, keyword) || parent) : parent
}

function readTreeExpansion(): string[] {
  try {
    const keys = JSON.parse(sessionStorage.getItem(expansionStorageKey) || '[]')
    return Array.isArray(keys) ? keys.filter(key => typeof key === 'string') : []
  } catch {
    return []
  }
}

function setTreeExpanded(node: VersionTreeNode, expanded: boolean): void {
  const keys = new Set(expandedTreeKeys.value)
  if (expanded) keys.add(node.key)
  else keys.delete(node.key)
  expandedTreeKeys.value = [...keys]
  try {
    sessionStorage.setItem(expansionStorageKey, JSON.stringify(expandedTreeKeys.value))
  } catch {
    return
  }
}

function filterTree(node: VersionTreeNode, keyword: string, ancestorMatched = false): VersionTreeNode | null {
  const nodeMatched = ancestorMatched || [node.cpn, node.name, node.description, node.app_version, node.firmware_version, node.test_commit_hash, node.test_commit_id, node.test_tag]
    .filter(Boolean)
    .some((value) => String(value).toLocaleLowerCase().includes(keyword))
  const children = nodeMatched
    ? node.children
    : node.children
      .map((child) => filterTree(child, keyword))
      .filter((child): child is VersionTreeNode => child !== null)
  if (!nodeMatched && node.nodeType === 'component' && !children.length) return null
  return { ...node, children }
}

function descriptionPreview(value: string): string {
  const text = value.replace(/\s+/g, ' ').trim()
  return text.length > 130 ? `${text.slice(0, 127)}...` : text || '—'
}

function shouldShowTestTag(data: VersionTreeNode): boolean {
  const tag = String(data.test_tag || '').trim()
  if (!tag) return false
  const commitHash = String(data.test_commit_hash || '').trim()
  return !commitHash || tag !== commitHash
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat(locale.value, { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }).format(date)
}

onMounted(() => {
  loadComparisonRules()
  void loadDuro()
})
</script>
