<template>
  <router-view v-slot="{ Component }">
    <transition name="kt-fade" mode="out-in">
      <component :is="Component" />
    </transition>
  </router-view>
</template>
