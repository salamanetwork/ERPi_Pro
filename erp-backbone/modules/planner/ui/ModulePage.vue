<script setup lang="ts">
import PlannerPage from '../../../frontend/src/PlannerPage.vue'
import type { Workspace } from '../../../frontend/src/api'
defineProps<{ workspace: Workspace }>()
</script>
<template><PlannerPage :workspace="workspace" /></template>
